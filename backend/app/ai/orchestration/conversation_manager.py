"""Conversation and AIPlan persistence coordination reusing Phase 2 conversation_service."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.ai.orchestration.exceptions import AIOrchestrationError
from app.ai.orchestration.schemas import ValidatedPlanStep
from app.core.constants import (
    AIPlanStatus,
    ConversationStatus,
    MessageRole,
    OrchestrationErrorCode,
    OrchestrationIntent,
    PlanComplexity,
)
from app.core.exceptions import NotFoundError
from app.core.security import sanitize_payload_for_audit
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.conversation import ConversationCreate, MessageCreate
from app.services import conversation_service
from app.utils.datetime_utils import utc_now


class OrchestrationConversationManager:
    """Persist conversation turns, clarification state, and structured AI plans."""

    def ensure_conversation(
        self,
        db: Session,
        *,
        conversation_id: UUID | None,
        initial_title: str | None = None,
    ) -> Conversation:
        """Fetch an active conversation or create a new one when conversation_id is omitted."""
        if conversation_id is None:
            title_candidate = (initial_title or "Assistant Session").strip()[:120]
            return conversation_service.create_conversation(
                db,
                ConversationCreate(title=title_candidate, status=ConversationStatus.ACTIVE),
            )
        return conversation_service.get_conversation(db, conversation_id)

    def get_existing_conversation(self, db: Session, conversation_id: UUID) -> Conversation:
        """Retrieve conversation cleanly or raise CONTEXT_BUILD_FAILED if unavailable."""
        try:
            return conversation_service.get_conversation(db, conversation_id)
        except NotFoundError as exc:
            raise AIOrchestrationError(
                OrchestrationErrorCode.CONTEXT_BUILD_FAILED,
                f"Conversation '{conversation_id}' was not found or has been deleted.",
                details={"conversation_id": str(conversation_id)},
            ) from exc

    def fetch_recent_messages(
        self,
        db: Session,
        conversation_id: UUID,
        *,
        limit: int = 12,
    ) -> tuple[list[Message], bool]:
        """Load only the newest `limit` chronological messages without fetching full history."""
        self.get_existing_conversation(db, conversation_id)
        total = (
            db.scalar(
                select(func.count())
                .select_from(Message)
                .where(Message.conversation_id == conversation_id)
            )
            or 0
        )
        if total == 0:
            return [], False

        offset = max(0, int(total) - limit)
        items = list(
            db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.created_at.asc(), Message.id.asc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, int(total) > limit

    def append_message(
        self,
        db: Session,
        conversation_id: UUID,
        *,
        role: MessageRole,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> Message:
        """Persist a sanitized message turn onto the existing conversation timeline."""
        safe_meta = sanitize_payload_for_audit(metadata) if metadata is not None else None
        return conversation_service.add_message(
            db,
            conversation_id,
            MessageCreate(role=role, content=content, metadata=safe_meta),
        )

    def get_latest_plan_for_conversation(
        self,
        db: Session,
        conversation_id: UUID,
    ) -> AIPlan | None:
        """Return the most recent non-cancelled AIPlan associated with a conversation."""
        stmt = (
            select(AIPlan)
            .options(selectinload(AIPlan.steps))
            .where(
                AIPlan.conversation_id == conversation_id,
                AIPlan.status != AIPlanStatus.CANCELLED.value,
            )
            .order_by(AIPlan.created_at.desc(), AIPlan.id.desc())
            .limit(1)
        )
        return db.scalar(stmt)

    def create_plan_record(
        self,
        db: Session,
        *,
        conversation_id: UUID,
        intent: OrchestrationIntent,
        confidence: float,
        user_request: str,
        summary: str,
        user_explanation: str,
        status: AIPlanStatus,
        estimated_complexity: PlanComplexity,
        requires_clarification: bool,
        clarification_question: str | None,
        collected_parameters: dict[str, Any] | None,
        missing_parameters: list[str] | None,
        validation_errors: list[str] | None,
        provider_id: str | None,
        model_id: str | None,
        is_validated: bool,
        validated_steps: list[ValidatedPlanStep],
    ) -> AIPlan:
        """Persist a structured AIPlan and ordered AIPlanStep records inside one transaction."""
        now = utc_now()
        plan = AIPlan(
            conversation_id=conversation_id,
            intent=intent.value,
            confidence=confidence,
            user_request=user_request,
            summary=summary[:500],
            user_explanation=user_explanation,
            status=status.value,
            estimated_complexity=estimated_complexity.value,
            requires_clarification=requires_clarification,
            clarification_question=clarification_question,
            collected_parameters=(
                sanitize_payload_for_audit(collected_parameters)
                if collected_parameters is not None
                else None
            ),
            missing_parameters=missing_parameters,
            validation_errors=validation_errors,
            provider_id=provider_id,
            model_id=model_id,
            is_validated=is_validated,
            created_at=now,
            updated_at=now,
        )
        for step in validated_steps:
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
        db.add(plan)
        db.commit()
        return self.get_plan(db, plan.id)

    def get_plan(self, db: Session, plan_id: UUID) -> AIPlan:
        """Fetch an AIPlan with ordered steps or raise NotFoundError."""
        stmt = (
            select(AIPlan)
            .options(selectinload(AIPlan.steps))
            .where(AIPlan.id == plan_id)
        )
        plan = db.scalar(stmt)
        if plan is None:
            raise NotFoundError("AIPlan", plan_id)
        return plan

    def list_plans(
        self,
        db: Session,
        *,
        conversation_id: UUID | None = None,
        status: AIPlanStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[AIPlan], int]:
        """List plans optionally filtered by conversation or status."""
        count_stmt = select(func.count()).select_from(AIPlan)
        items_stmt = select(AIPlan).options(selectinload(AIPlan.steps))

        if conversation_id is not None:
            count_stmt = count_stmt.where(AIPlan.conversation_id == conversation_id)
            items_stmt = items_stmt.where(AIPlan.conversation_id == conversation_id)
        if status is not None:
            count_stmt = count_stmt.where(AIPlan.status == status.value)
            items_stmt = items_stmt.where(AIPlan.status == status.value)

        total = db.scalar(count_stmt) or 0
        items = list(
            db.scalars(
                items_stmt.order_by(AIPlan.created_at.desc(), AIPlan.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, int(total)
