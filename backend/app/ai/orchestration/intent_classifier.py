"""AI-powered intent classifier with deterministic schema and clarification guardrails."""

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.ai.exceptions import AIProviderError
from app.ai.orchestration.exceptions import AIOrchestrationError
from app.ai.orchestration.model_router import ModelRouter
from app.ai.orchestration.prompt_manager import PromptManager
from app.ai.orchestration.schemas import (
    ConversationContextSnapshot,
    IntentClassificationResult,
)
from app.core.constants import OrchestrationErrorCode, OrchestrationIntent
from app.core.security import sanitize_payload_for_audit


class IntentClassifier:
    """Classify natural-language requests into structured intents via configured AI provider."""

    def __init__(
        self,
        *,
        model_router: ModelRouter,
        prompt_manager: PromptManager,
    ) -> None:
        self._router = model_router
        self._prompts = prompt_manager

    async def classify(
        self,
        db: Session,
        *,
        user_message: str,
        context: ConversationContextSnapshot,
        provider_id: str | None = None,
        model_id: str | None = None,
    ) -> tuple[IntentClassificationResult, str, str]:
        """Classify user intent cleanly without inventing missing paths or arguments."""
        system_prompt, user_prompt = self._prompts.build_intent_prompts(
            user_message=user_message,
            context=context,
        )

        try:
            gen_result = await self._router.generate_structured_json(
                db,
                stage="intent_classification",
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                provider_id=provider_id,
                model_id=model_id,
            )
        except AIProviderError as exc:
            raise AIOrchestrationError(
                OrchestrationErrorCode.INTENT_CLASSIFICATION_FAILED,
                f"Failed to classify intent from AI provider response: {exc.message}",
            ) from exc
        except AIOrchestrationError as exc:
            # Map INVALID_RESPONSE from JSON mode into deterministic INTENT_CLASSIFICATION_FAILED.
            if (
                exc.orchestration_error_code == OrchestrationErrorCode.PROVIDER_UNAVAILABLE
                and exc.details
                and exc.details.get("provider_error_code") == "INVALID_RESPONSE"
            ):
                raise AIOrchestrationError(
                    OrchestrationErrorCode.INTENT_CLASSIFICATION_FAILED,
                    "AI provider returned malformed JSON during intent classification.",
                ) from exc
            raise

        raw_struct = gen_result.structured_output
        if not isinstance(raw_struct, dict):
            raise AIOrchestrationError(
                OrchestrationErrorCode.INTENT_CLASSIFICATION_FAILED,
                "Intent classifier output must be a JSON object.",
            )

        try:
            parsed = IntentClassificationResult.model_validate(raw_struct)
        except ValidationError as exc:
            raise AIOrchestrationError(
                OrchestrationErrorCode.INTENT_CLASSIFICATION_FAILED,
                "AI intent classification output failed schema validation.",
                details={"errors": [err.get("msg", "Invalid field") for err in exc.errors()]},
            ) from exc

        safe_entities = sanitize_payload_for_audit(parsed.entities)
        requires_clarification = parsed.requires_clarification or (
            parsed.intent == OrchestrationIntent.CLARIFICATION_REQUIRED
        )
        question = parsed.clarification_question.strip() if parsed.clarification_question else None

        if parsed.missing_parameters and not requires_clarification:
            requires_clarification = True
        if requires_clarification and not question:
            if parsed.missing_parameters:
                fields = ", ".join(parsed.missing_parameters[:3])
                question = f"Could you clarify the missing details ({fields}) before I build the plan?"
            else:
                question = "Could you clarify the exact target or action you want me to plan?"

        normalized = IntentClassificationResult(
            intent=parsed.intent,
            confidence=round(parsed.confidence, 3),
            entities=safe_entities if isinstance(safe_entities, dict) else {},
            required_parameters=list(parsed.required_parameters),
            missing_parameters=list(parsed.missing_parameters),
            requires_clarification=requires_clarification,
            clarification_question=question if requires_clarification else None,
            reasoning=parsed.reasoning,
        )
        return normalized, gen_result.provider_id, gen_result.model
