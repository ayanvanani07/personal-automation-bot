"""Structured AI plan generator consuming bounded context and discovered tools."""

from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.ai.orchestration.exceptions import AIOrchestrationError
from app.ai.orchestration.model_router import ModelRouter
from app.ai.orchestration.prompt_manager import PromptManager
from app.ai.orchestration.schemas import (
    AIPlanProposal,
    ConversationContextSnapshot,
    IntentClassificationResult,
)
from app.core.constants import OrchestrationErrorCode
from app.core.security import sanitize_payload_for_audit


class StructuredPlanner:
    """Request structured tool-step plans from the configured AI provider without executing them."""

    def __init__(
        self,
        *,
        model_router: ModelRouter,
        prompt_manager: PromptManager,
    ) -> None:
        self._router = model_router
        self._prompts = prompt_manager

    async def generate_plan_proposal(
        self,
        db: Session,
        *,
        user_message: str,
        classification: IntentClassificationResult,
        context: ConversationContextSnapshot,
        provider_id: str | None = None,
        model_id: str | None = None,
    ) -> tuple[AIPlanProposal, dict[str, Any], str, str]:
        """Request a structured JSON plan proposal from the AI provider."""
        system_prompt, user_prompt = self._prompts.build_planning_prompts(
            user_message=user_message,
            classification=classification,
            context=context,
        )

        try:
            gen_result = await self._router.generate_structured_json(
                db,
                stage="plan_generation",
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                provider_id=provider_id,
                model_id=model_id,
            )
        except AIOrchestrationError as exc:
            if (
                exc.orchestration_error_code == OrchestrationErrorCode.PROVIDER_UNAVAILABLE
                and exc.details
                and exc.details.get("provider_error_code") == "INVALID_RESPONSE"
            ):
                raise AIOrchestrationError(
                    OrchestrationErrorCode.PLAN_GENERATION_FAILED,
                    "AI provider returned malformed JSON during plan generation.",
                ) from exc
            raise

        raw_struct = gen_result.structured_output
        if not isinstance(raw_struct, dict):
            raise AIOrchestrationError(
                OrchestrationErrorCode.PLAN_GENERATION_FAILED,
                "Structured plan output must be a JSON object.",
            )

        try:
            proposal = AIPlanProposal.model_validate(raw_struct)
        except ValidationError as exc:
            raise AIOrchestrationError(
                OrchestrationErrorCode.PLAN_GENERATION_FAILED,
                "AI-generated plan payload failed Pydantic schema validation.",
                details={"errors": [err.get("msg", "Invalid field") for err in exc.errors()]},
            ) from exc

        merged_collected: dict[str, Any] = {}
        for source in (
            context.collected_parameters,
            classification.entities,
            proposal.collected_parameters,
        ):
            if isinstance(source, dict):
                merged_collected.update(source)
        safe_collected = sanitize_payload_for_audit(merged_collected)
        return (
            proposal,
            safe_collected if isinstance(safe_collected, dict) else {},
            gen_result.provider_id,
            gen_result.model,
        )
