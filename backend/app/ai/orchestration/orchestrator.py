"""Central AIOrchestrator coordinating intent, context, planning, validation, and events."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.orchestration.context_builder import ContextBuilder
from app.ai.orchestration.conversation_manager import OrchestrationConversationManager
from app.ai.orchestration.exceptions import AIOrchestrationError
from app.ai.orchestration.intent_classifier import IntentClassifier
from app.ai.orchestration.model_router import ModelRouter
from app.ai.orchestration.plan_validator import PlanValidator
from app.ai.orchestration.planner import StructuredPlanner
from app.ai.orchestration.ports import (
    MemoryContextPort,
    SecurityEvaluationPort,
    ToolCatalogPort,
    WorkflowContextPort,
)
from app.ai.orchestration.prompt_manager import PromptManager
from app.ai.orchestration.response_generator import ResponseGenerator
from app.ai.orchestration.schemas import (
    AIPlanProposal,
    AIPlanResponse,
    AIPlanStepResponse,
    ChatOrchestrationRequest,
    ChatOrchestrationResponse,
    ContinueConversationRequest,
    PlanRequest,
    PlanStepProposal,
    PlanValidationResponse,
    UnderstandRequest,
    UnderstandResponse,
)
from app.ai.orchestration.tool_discovery import ToolDiscoveryService
from app.ai.provider_manager import AIProviderManager
from app.core.config import Settings
from app.core.constants import (
    AIPlanStatus,
    LogLevel,
    MessageRole,
    OrchestrationErrorCode,
    OrchestrationIntent,
    PlanComplexity,
)
from app.core.security import sanitize_payload_for_audit
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.ai_plan import AIPlan, AIPlanStep
from app.security.audit_manager import AuditManager
from app.utils.datetime_utils import utc_now

_audit_manager = AuditManager()


class AIOrchestrator:
    """Coordinate intent understanding, context assembly, structured planning, and validation."""

    def __init__(
        self,
        *,
        provider_manager: AIProviderManager,
        tool_catalog: ToolCatalogPort,
        security_evaluator: SecurityEvaluationPort,
        settings: Settings,
        event_manager: EventManager | None = None,
        memory_port: MemoryContextPort | None = None,
        workflow_port: WorkflowContextPort | None = None,
    ) -> None:
        self._event_manager = event_manager
        self._prompt_manager = PromptManager()
        self._conversation_manager = OrchestrationConversationManager()
        self._tool_discovery = ToolDiscoveryService(tool_catalog)
        self._model_router = ModelRouter(provider_manager, event_manager=event_manager)
        self._context_builder = ContextBuilder(
            conversation_manager=self._conversation_manager,
            tool_discovery=self._tool_discovery,
            provider_manager=provider_manager,
            memory_port=memory_port,
            workflow_port=workflow_port,
        )
        self._classifier = IntentClassifier(
            model_router=self._model_router,
            prompt_manager=self._prompt_manager,
        )
        self._planner = StructuredPlanner(
            model_router=self._model_router,
            prompt_manager=self._prompt_manager,
        )
        self._validator = PlanValidator(
            tool_catalog=tool_catalog,
            security_evaluator=security_evaluator,
            allowed_roots=settings.resolved_allowed_filesystem_roots,
        )
        self._responder = ResponseGenerator()

    def _emit(self, event_type: EventType, payload: dict[str, object]) -> None:
        if self._event_manager is not None:
            self._event_manager.publish_sync(event_type, payload)

    def _record_audit(
        self,
        db: Session,
        *,
        event_type: str,
        message: str,
        level: LogLevel = LogLevel.INFO,
        metadata: dict[str, object] | None = None,
    ) -> None:
        _audit_manager.record(
            db,
            level=level,
            event_type=event_type,
            message=message,
            metadata=metadata,
        )

    def _to_plan_response(self, plan: AIPlan) -> AIPlanResponse:
        return AIPlanResponse.model_validate(plan)

    async def understand(
        self,
        db: Session,
        payload: UnderstandRequest,
    ) -> UnderstandResponse:
        """Classify a natural-language instruction and report discovered relevant tools."""
        context = self._context_builder.build(
            db,
            conversation_id=payload.conversation_id,
            provider_id_override=payload.provider_id,
            model_id_override=payload.model_id,
            query_text=payload.message,
        )

        try:
            classification, provider_id, model_id = await self._classifier.classify(
                db,
                user_message=payload.message,
                context=context,
                provider_id=payload.provider_id,
                model_id=payload.model_id,
            )
        except AIOrchestrationError as exc:
            self._emit(
                EventType.AI_ORCHESTRATION_FAILED,
                {"stage": "understand", "error_code": exc.error_code},
            )
            self._record_audit(
                db,
                level=LogLevel.WARNING,
                event_type="ai.orchestration_failed",
                message=f"Intent understanding failed ({exc.error_code}).",
                metadata={"stage": "understand", "error_code": exc.error_code},
            )
            raise

        self._emit(
            EventType.AI_INTENT_DETECTED,
            {
                "conversation_id": str(payload.conversation_id) if payload.conversation_id else None,
                "intent": classification.intent.value,
                "confidence": classification.confidence,
                "requires_clarification": classification.requires_clarification,
            },
        )
        self._record_audit(
            db,
            event_type="ai.intent_detected",
            message=f"Classified intent as '{classification.intent.value}'.",
            metadata={
                "intent": classification.intent.value,
                "confidence": classification.confidence,
                "requires_clarification": classification.requires_clarification,
            },
        )

        relevant_tools = self._tool_discovery.discover_for_intent(db, classification.intent)
        return UnderstandResponse(
            conversation_id=payload.conversation_id,
            classification=classification,
            relevant_tools=relevant_tools,
            provider_id=provider_id,
            model_id=model_id,
        )

    async def _run_planning_pipeline(
        self,
        db: Session,
        *,
        conversation_id: UUID,
        user_message: str,
        task_id: UUID | None,
        provider_id: str | None,
        model_id: str | None,
        raise_on_unsupported: bool,
    ) -> tuple[
        AIPlanResponse | None,
        UnderstandResponse,
        str,
        str | None,
    ]:
        base_context = self._context_builder.build(
            db,
            conversation_id=conversation_id,
            task_id=task_id,
            provider_id_override=provider_id,
            model_id_override=model_id,
            query_text=user_message,
        )

        classification, active_provider, active_model = await self._classifier.classify(
            db,
            user_message=user_message,
            context=base_context,
            provider_id=provider_id,
            model_id=model_id,
        )
        self._emit(
            EventType.AI_INTENT_DETECTED,
            {
                "conversation_id": str(conversation_id),
                "intent": classification.intent.value,
                "confidence": classification.confidence,
                "requires_clarification": classification.requires_clarification,
            },
        )

        relevant_tools = self._tool_discovery.discover_for_intent(db, classification.intent)
        understand_res = UnderstandResponse(
            conversation_id=conversation_id,
            classification=classification,
            relevant_tools=relevant_tools,
            provider_id=active_provider,
            model_id=active_model,
        )

        if classification.requires_clarification:
            question = (
                classification.clarification_question
                or "Could you clarify the missing details before I prepare a plan?"
            )
            merged_collected: dict[str, object] = {}
            if isinstance(base_context.collected_parameters, dict):
                merged_collected.update(base_context.collected_parameters)
            if isinstance(classification.entities, dict):
                merged_collected.update(classification.entities)

            plan_row = self._conversation_manager.create_plan_record(
                db,
                conversation_id=conversation_id,
                intent=classification.intent,
                confidence=classification.confidence,
                user_request=user_message,
                summary="Clarification needed before planning",
                user_explanation=question,
                status=AIPlanStatus.CLARIFICATION_REQUIRED,
                estimated_complexity=PlanComplexity.LOW,
                requires_clarification=True,
                clarification_question=question,
                collected_parameters=merged_collected,
                missing_parameters=classification.missing_parameters,
                validation_errors=None,
                provider_id=active_provider,
                model_id=active_model,
                is_validated=False,
                validated_steps=[],
            )
            plan_dto = self._to_plan_response(plan_row)
            self._emit(
                EventType.AI_CLARIFICATION_REQUIRED,
                {
                    "conversation_id": str(conversation_id),
                    "plan_id": str(plan_dto.id),
                    "missing_parameters": classification.missing_parameters,
                },
            )
            clarification_reply = self._responder.format_clarification_reply(
                question=question,
            )
            return plan_dto, understand_res, active_provider, clarification_reply

        if classification.intent == OrchestrationIntent.GENERAL_QUESTION:
            if raise_on_unsupported:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.UNSUPPORTED_INTENT,
                    "This request is a general question rather than an actionable tool plan. Use /api/v1/ai/chat for dialogue.",
                    details={"intent": classification.intent.value},
                )
            sys_p, usr_p = self._prompt_manager.build_general_chat_prompts(
                user_message=user_message,
                context=base_context,
            )
            chat_reply = await self._model_router.generate_text(
                db,
                stage="general_response",
                system_prompt=sys_p,
                user_prompt=usr_p,
                provider_id=active_provider,
                model_id=active_model,
            )
            return None, understand_res, chat_reply.provider_id, chat_reply.content

        if (
            classification.intent == OrchestrationIntent.UNSUPPORTED_REQUEST
            or self._tool_discovery.is_future_phase_intent(classification.intent)
        ):
            if raise_on_unsupported:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.UNSUPPORTED_INTENT,
                    self._responder.format_future_capability_reply(classification.intent),
                    details={"intent": classification.intent.value},
                )
            return (
                None,
                understand_res,
                active_provider,
                self._responder.format_future_capability_reply(classification.intent),
            )

        plan_context = self._context_builder.build(
            db,
            conversation_id=conversation_id,
            task_id=task_id,
            tools_override=relevant_tools,
            provider_id_override=active_provider,
            model_id_override=active_model,
            query_text=user_message,
            intent_hint=classification.intent,
        )

        proposal, collected_params, used_provider, used_model = (
            await self._planner.generate_plan_proposal(
                db,
                user_message=user_message,
                classification=classification,
                context=plan_context,
                provider_id=active_provider,
                model_id=active_model,
            )
        )

        outcome = self._validator.validate(db, proposal)
        clarification_q = proposal.clarification_question if proposal.requires_clarification else None
        plan_row = self._conversation_manager.create_plan_record(
            db,
            conversation_id=conversation_id,
            intent=classification.intent,
            confidence=classification.confidence,
            user_request=user_message,
            summary=proposal.summary,
            user_explanation=proposal.user_explanation,
            status=outcome.status,
            estimated_complexity=proposal.estimated_complexity,
            requires_clarification=proposal.requires_clarification,
            clarification_question=clarification_q,
            collected_parameters=collected_params,
            missing_parameters=proposal.missing_parameters,
            validation_errors=outcome.errors or None,
            provider_id=used_provider,
            model_id=used_model,
            is_validated=outcome.is_validated,
            validated_steps=outcome.steps,
        )
        plan_dto = self._to_plan_response(plan_row)

        if plan_dto.requires_clarification:
            self._emit(
                EventType.AI_CLARIFICATION_REQUIRED,
                {
                    "conversation_id": str(conversation_id),
                    "plan_id": str(plan_dto.id),
                    "missing_parameters": proposal.missing_parameters,
                },
            )
        else:
            self._emit(
                EventType.AI_PLAN_GENERATED,
                {
                    "conversation_id": str(conversation_id),
                    "plan_id": str(plan_dto.id),
                    "intent": plan_dto.intent.value,
                    "steps_count": len(plan_dto.steps),
                },
            )
            self._emit(
                EventType.AI_PLAN_VALIDATION_COMPLETED,
                {
                    "plan_id": str(plan_dto.id),
                    "status": plan_dto.status.value,
                    "is_validated": plan_dto.is_validated,
                    "has_approval_required_steps": outcome.has_approval_required_steps,
                    "has_blocked_steps": outcome.has_blocked_steps,
                },
            )

        self._record_audit(
            db,
            event_type="ai.plan_generated",
            message=f"Generated AI plan '{plan_dto.id}' with status '{plan_dto.status.value}'.",
            metadata={
                "plan_id": str(plan_dto.id),
                "conversation_id": str(conversation_id),
                "intent": plan_dto.intent.value,
                "status": plan_dto.status.value,
                "steps_count": len(plan_dto.steps),
            },
        )
        reply_text = self._responder.format_plan_reply(
            plan=plan_dto,
            classification=classification,
        )
        return plan_dto, understand_res, used_provider, reply_text

    async def generate_plan(
        self,
        db: Session,
        payload: PlanRequest,
    ) -> AIPlanResponse:
        """Create and validate a structured plan associated with a conversation."""
        conversation = self._conversation_manager.ensure_conversation(
            db,
            conversation_id=payload.conversation_id,
            initial_title=payload.message[:80],
        )
        try:
            plan_dto, _, _, _ = await self._run_planning_pipeline(
                db,
                conversation_id=conversation.id,
                user_message=payload.message,
                task_id=payload.task_id,
                provider_id=payload.provider_id,
                model_id=payload.model_id,
                raise_on_unsupported=True,
            )
        except AIOrchestrationError as exc:
            self._emit(
                EventType.AI_ORCHESTRATION_FAILED,
                {
                    "stage": "plan",
                    "conversation_id": str(conversation.id),
                    "error_code": exc.error_code,
                },
            )
            self._record_audit(
                db,
                level=LogLevel.WARNING,
                event_type="ai.orchestration_failed",
                message=f"Plan generation failed ({exc.error_code}).",
                metadata={"stage": "plan", "error_code": exc.error_code},
            )
            raise

        if plan_dto is None:
            raise AIOrchestrationError(
                OrchestrationErrorCode.PLAN_GENERATION_FAILED,
                "Plan pipeline completed without returning a plan.",
            )
        return plan_dto

    async def chat(
        self,
        db: Session,
        payload: ChatOrchestrationRequest,
    ) -> ChatOrchestrationResponse:
        """Handle natural-language dialogue, intent detection, clarification, and planning."""
        conversation = self._conversation_manager.ensure_conversation(
            db,
            conversation_id=payload.conversation_id,
            initial_title=payload.title or payload.message[:80],
        )
        user_msg = self._conversation_manager.append_message(
            db,
            conversation.id,
            role=MessageRole.USER,
            content=payload.message,
        )

        try:
            plan_dto, understand_res, used_provider, reply_text = await self._run_planning_pipeline(
                db,
                conversation_id=conversation.id,
                user_message=payload.message,
                task_id=payload.task_id,
                provider_id=payload.provider_id,
                model_id=payload.model_id,
                raise_on_unsupported=False,
            )
        except AIOrchestrationError as exc:
            self._emit(
                EventType.AI_ORCHESTRATION_FAILED,
                {
                    "stage": "chat",
                    "conversation_id": str(conversation.id),
                    "error_code": exc.error_code,
                },
            )
            self._record_audit(
                db,
                level=LogLevel.WARNING,
                event_type="ai.orchestration_failed",
                message=f"AI chat orchestration failed ({exc.error_code}).",
                metadata={"stage": "chat", "error_code": exc.error_code},
            )
            raise

        assistant_text = (reply_text or "").strip() or "Prepared your response."
        assistant_msg = self._conversation_manager.append_message(
            db,
            conversation.id,
            role=MessageRole.ASSISTANT,
            content=assistant_text,
            metadata=sanitize_payload_for_audit(
                {
                    "intent": understand_res.classification.intent.value,
                    "plan_id": str(plan_dto.id) if plan_dto else None,
                    "provider_id": used_provider,
                    "model_id": understand_res.model_id,
                }
            ),
        )

        return ChatOrchestrationResponse(
            conversation_id=conversation.id,
            user_message_id=user_msg.id,
            assistant_message_id=assistant_msg.id,
            assistant_message=assistant_text,
            classification=understand_res.classification,
            plan=plan_dto,
            provider_id=used_provider,
            model_id=understand_res.model_id,
        )

    async def continue_conversation(
        self,
        db: Session,
        conversation_id: UUID,
        payload: ContinueConversationRequest,
    ) -> ChatOrchestrationResponse:
        """Continue an active conversation or answer a pending clarification question."""
        self._conversation_manager.get_existing_conversation(db, conversation_id)
        return await self.chat(
            db,
            ChatOrchestrationRequest(
                message=payload.message,
                conversation_id=conversation_id,
                provider_id=payload.provider_id,
                model_id=payload.model_id,
            ),
        )

    def get_plan(self, db: Session, plan_id: UUID) -> AIPlanResponse:
        return self._to_plan_response(self._conversation_manager.get_plan(db, plan_id))

    def list_plans(
        self,
        db: Session,
        *,
        conversation_id: UUID | None = None,
        status: AIPlanStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[AIPlanResponse], int]:
        rows, total = self._conversation_manager.list_plans(
            db,
            conversation_id=conversation_id,
            status=status,
            limit=limit,
            offset=offset,
        )
        return [self._to_plan_response(row) for row in rows], total

    def validate_plan(self, db: Session, plan_id: UUID) -> PlanValidationResponse:
        """Re-run server-side validation and policy/risk classification on a persisted plan."""
        plan = self._conversation_manager.get_plan(db, plan_id)
        if plan.status == AIPlanStatus.CANCELLED.value:
            raise AIOrchestrationError(
                OrchestrationErrorCode.PLAN_VALIDATION_FAILED,
                f"Plan '{plan_id}' has been cancelled and cannot be validated.",
                details={"plan_id": str(plan_id)},
            )

        proposal = AIPlanProposal(
            summary=plan.summary,
            requires_clarification=plan.requires_clarification,
            clarification_question=plan.clarification_question,
            collected_parameters=plan.collected_parameters or {},
            missing_parameters=plan.missing_parameters or [],
            estimated_complexity=PlanComplexity(plan.estimated_complexity),
            user_explanation=plan.user_explanation,
            steps=[
                PlanStepProposal(
                    step_id=step.step_id,
                    tool_name=step.tool_name,
                    description=step.description,
                    parameters=step.parameters or {},
                    depends_on=list(step.depends_on or []),
                )
                for step in plan.steps
            ],
        )

        now = utc_now()
        try:
            outcome = self._validator.validate(db, proposal)
        except AIOrchestrationError as exc:
            plan.status = AIPlanStatus.VALIDATION_FAILED.value
            plan.is_validated = False
            plan.validation_errors = [exc.message]
            plan.updated_at = now
            db.commit()
            db.refresh(plan)
            self._emit(
                EventType.AI_PLAN_VALIDATION_COMPLETED,
                {
                    "plan_id": str(plan.id),
                    "status": plan.status,
                    "is_validated": False,
                    "errors": [exc.message],
                },
            )
            return PlanValidationResponse(
                plan_id=plan.id,
                is_valid=False,
                status=AIPlanStatus.VALIDATION_FAILED,
                has_approval_required_steps=False,
                has_blocked_steps=False,
                errors=[exc.message],
                plan=self._to_plan_response(plan),
            )

        plan.status = outcome.status.value
        plan.is_validated = outcome.is_validated
        plan.validation_errors = outcome.errors or None
        plan.updated_at = now

        plan.steps.clear()
        db.flush()
        for step in outcome.steps:
            plan.steps.append(
                AIPlanStep(
                    step_id=step.step_id,
                    sequence=step.sequence,
                    tool_name=step.tool_name,
                    description=step.description,
                    parameters=sanitize_payload_for_audit(step.parameters),
                    depends_on=list(step.depends_on),
                    risk_level=step.risk_level.value,
                    policy_decision=step.policy_decision.value,
                    requires_approval=step.requires_approval,
                    policy_reason=step.policy_reason,
                    validation_status=step.validation_status,
                    created_at=now,
                )
            )
        db.commit()
        refreshed = self._conversation_manager.get_plan(db, plan.id)
        plan_dto = self._to_plan_response(refreshed)

        self._emit(
            EventType.AI_PLAN_VALIDATION_COMPLETED,
            {
                "plan_id": str(plan.id),
                "status": plan_dto.status.value,
                "is_validated": outcome.is_validated,
                "has_approval_required_steps": outcome.has_approval_required_steps,
                "has_blocked_steps": outcome.has_blocked_steps,
            },
        )
        self._record_audit(
            db,
            event_type="ai.plan_validated",
            message=f"Re-validated plan '{plan.id}' -> status '{plan_dto.status.value}'.",
            metadata={
                "plan_id": str(plan.id),
                "status": plan_dto.status.value,
                "is_validated": outcome.is_validated,
            },
        )

        return PlanValidationResponse(
            plan_id=plan.id,
            is_valid=outcome.is_validated,
            status=outcome.status,
            has_approval_required_steps=outcome.has_approval_required_steps,
            has_blocked_steps=outcome.has_blocked_steps,
            errors=outcome.errors,
            plan=plan_dto,
        )

    def cancel_plan(self, db: Session, plan_id: UUID) -> AIPlanResponse:
        """Cancel a proposed or validated plan cleanly."""
        plan = self._conversation_manager.get_plan(db, plan_id)
        if plan.status != AIPlanStatus.CANCELLED.value:
            now = utc_now()
            plan.status = AIPlanStatus.CANCELLED.value
            plan.is_validated = False
            plan.cancelled_at = now
            plan.updated_at = now
            db.commit()
            plan = self._conversation_manager.get_plan(db, plan.id)
            self._record_audit(
                db,
                event_type="ai.plan_cancelled",
                message=f"Cancelled AI plan '{plan.id}'.",
                metadata={"plan_id": str(plan.id)},
            )
            self._emit(
                EventType.AI_PLAN_VALIDATION_COMPLETED,
                {"plan_id": str(plan.id), "status": AIPlanStatus.CANCELLED.value},
            )
        return self._to_plan_response(plan)


def serialize_step_responses(plan: AIPlan) -> list[AIPlanStepResponse]:
    return [AIPlanStepResponse.model_validate(step) for step in plan.steps]
