"""Controlled candidate memory extraction pipeline from conversations and executions."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.constants import (
    ExecutionStatus,
    MemoryCategory,
    MemorySourceType,
    MemoryType,
    MessageRole,
)
from app.core.exceptions import NotFoundError
from app.events.event_types import EventType
from app.memory.exceptions import MemoryError
from app.memory.memory_classifier import MemoryClassifier, extract_structured_hints
from app.memory.memory_decay import compute_expires_at
from app.memory.memory_events import MemoryEventPublisher
from app.memory.memory_policy import contains_sensitive_secret, sanitize_memory_text
from app.memory.memory_store import MemoryStore
from app.memory.memory_validator import MemoryValidator
from app.memory.schemas import MemoryExtractionCandidate, MemoryExtractionResponse
from app.models.automation_execution import AutomationExecution
from app.models.conversation import Conversation
from app.models.message import Message

_INTEGRATION_TOOL_PREFIXES = ("gmail_", "calendar_", "github_", "browser_")


class MemoryExtractor:
    """Identify useful, non-secret, deduplicated memory candidates from finished activities."""

    def __init__(
        self,
        *,
        store: MemoryStore,
        validator: MemoryValidator,
        classifier: MemoryClassifier | None = None,
        events: MemoryEventPublisher | None = None,
    ) -> None:
        self._store = store
        self._validator = validator
        self._classifier = classifier or MemoryClassifier()
        self._events = events or MemoryEventPublisher()

    def _try_store_candidate(
        self,
        db: Session,
        *,
        category: MemoryCategory,
        memory_type: MemoryType,
        title: str,
        content: str,
        source_type: MemorySourceType,
        source_reference: str | None,
        confidence_score: float,
        importance_score: float,
        metadata: dict[str, object],
        temporary_ttl_seconds: int,
        require_approval_for_persistent: bool,
        approve_immediately: bool,
        candidates_out: list[MemoryExtractionCandidate],
        counters: dict[str, int],
    ) -> None:
        # Never persist secrets or sensitive PII
        if contains_sensitive_secret(f"{title}\n{content}") is not None:
            counters["blocked_sensitive"] += 1
            candidates_out.append(
                MemoryExtractionCandidate(
                    category=category,
                    memory_type=memory_type,
                    title=sanitize_memory_text(title, max_chars=200),
                    content="[BLOCKED_SENSITIVE_CONTENT]",
                    source_type=source_type,
                    source_reference=source_reference,
                    confidence_score=confidence_score,
                    importance_score=importance_score,
                    temporary=(category == MemoryCategory.TEMPORARY_CONTEXT),
                    stored_memory_id=None,
                    status="blocked_sensitive",
                )
            )
            return

        explicit_approval: bool | None = True if approve_immediately else None
        try:
            validated = self._validator.validate_create(
                category=category,
                memory_type=memory_type,
                title=title,
                content=content,
                source_type=source_type,
                source_reference=source_reference,
                importance_score=importance_score,
                confidence_score=confidence_score,
                is_important=False,
                explicit_approval=explicit_approval,
                require_approval_for_persistent=require_approval_for_persistent,
                metadata=metadata,
                is_automatic_extraction=not approve_immediately,
            )
        except MemoryError as exc:
            counters["blocked_untrusted"] += 1
            candidates_out.append(
                MemoryExtractionCandidate(
                    category=category,
                    memory_type=memory_type,
                    title=sanitize_memory_text(title, max_chars=200),
                    content=sanitize_memory_text(content, max_chars=500),
                    source_type=source_type,
                    source_reference=source_reference,
                    confidence_score=confidence_score,
                    importance_score=importance_score,
                    temporary=(category == MemoryCategory.TEMPORARY_CONTEXT),
                    stored_memory_id=None,
                    status=f"blocked:{exc.error_code.lower()}",
                )
            )
            return

        dup = self._store.find_duplicate(
            db,
            category=validated.category,
            content_hash=validated.content_hash,
        )
        if dup is not None:
            counters["skipped_duplicate"] += 1
            candidates_out.append(
                MemoryExtractionCandidate(
                    category=validated.category,
                    memory_type=validated.memory_type,
                    title=validated.title,
                    content=validated.content,
                    source_type=validated.source_type,
                    source_reference=validated.source_reference,
                    confidence_score=validated.confidence_score,
                    importance_score=validated.importance_score,
                    temporary=(validated.category == MemoryCategory.TEMPORARY_CONTEXT),
                    stored_memory_id=dup.id,
                    status="duplicate_skipped",
                )
            )
            return

        expires_at = compute_expires_at(
            category=validated.category,
            explicit_expires_at=None,
            ttl_seconds=None,
            default_temporary_ttl_seconds=temporary_ttl_seconds,
        )
        row = self._store.create_memory(
            db,
            memory_type=validated.memory_type.value,
            category=validated.category.value,
            title=validated.title,
            content=validated.content,
            normalized_content=validated.normalized_content,
            content_hash=validated.content_hash,
            source_type=validated.source_type.value,
            source_reference=validated.source_reference,
            confidence_score=validated.confidence_score,
            importance_score=validated.importance_score,
            is_user_approved=validated.policy_decision.is_user_approved,
            is_important=validated.is_important,
            metadata_json=validated.metadata,
            expires_at=expires_at,
        )
        counters["extracted"] += 1
        candidates_out.append(
            MemoryExtractionCandidate(
                category=validated.category,
                memory_type=validated.memory_type,
                title=row.title,
                content=row.content,
                source_type=validated.source_type,
                source_reference=validated.source_reference,
                confidence_score=row.confidence_score,
                importance_score=row.importance_score,
                temporary=(validated.category == MemoryCategory.TEMPORARY_CONTEXT),
                stored_memory_id=row.id,
                status="stored_approved" if row.is_user_approved else "stored_pending_approval",
            )
        )

    def extract_from_conversation(
        self,
        db: Session,
        conversation_id: UUID,
        *,
        temporary_ttl_seconds: int,
        require_approval_for_persistent: bool,
        approve_immediately: bool = False,
        max_messages: int = 10,
    ) -> MemoryExtractionResponse:
        conv = db.get(Conversation, conversation_id)
        if conv is None:
            raise NotFoundError("Conversation", conversation_id)

        recent_msgs = list(
            db.scalars(
                select(Message)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.role == MessageRole.USER.value,
                )
                .order_by(Message.created_at.desc())
                .limit(max_messages)
            ).all()
        )
        recent_msgs.reverse()

        counters = {
            "extracted": 0,
            "skipped_duplicate": 0,
            "blocked_sensitive": 0,
            "blocked_untrusted": 0,
        }
        candidates: list[MemoryExtractionCandidate] = []

        for msg in recent_msgs:
            # Skip automated external integration markers or untrusted prompt-blocks
            if "untrusted_source" in msg.content.lower():
                counters["blocked_untrusted"] += 1
                continue
            signal = self._classifier.classify_text(msg.content)
            if signal is None:
                continue
            self._try_store_candidate(
                db,
                category=signal.category,
                memory_type=signal.memory_type,
                title=signal.title,
                content=signal.content,
                source_type=MemorySourceType.CONVERSATION,
                source_reference=f"conversation:{conversation_id}",
                confidence_score=signal.confidence_score,
                importance_score=signal.importance_score,
                metadata=signal.metadata,
                temporary_ttl_seconds=temporary_ttl_seconds,
                require_approval_for_persistent=require_approval_for_persistent,
                approve_immediately=approve_immediately,
                candidates_out=candidates,
                counters=counters,
            )

        if counters["extracted"] > 0:
            self._events.emit(
                EventType.MEMORY_EXTRACTED,
                extra={
                    "source": "conversation",
                    "conversation_id": str(conversation_id),
                    "extracted_count": counters["extracted"],
                },
            )

        return MemoryExtractionResponse(
            extracted_count=counters["extracted"],
            skipped_duplicate_count=counters["skipped_duplicate"],
            blocked_sensitive_count=counters["blocked_sensitive"],
            blocked_untrusted_count=counters["blocked_untrusted"],
            candidates=candidates,
        )

    def extract_from_execution(
        self,
        db: Session,
        execution_id: UUID,
        *,
        temporary_ttl_seconds: int,
        require_approval_for_persistent: bool,
        approve_immediately: bool = False,
    ) -> MemoryExtractionResponse:
        execution = db.scalar(
            select(AutomationExecution)
            .options(selectinload(AutomationExecution.plan), selectinload(AutomationExecution.steps))
            .where(AutomationExecution.id == execution_id)
        )
        if execution is None:
            raise NotFoundError("AutomationExecution", execution_id)

        counters = {
            "extracted": 0,
            "skipped_duplicate": 0,
            "blocked_sensitive": 0,
            "blocked_untrusted": 0,
        }
        candidates: list[MemoryExtractionCandidate] = []

        if execution.status not in {
            ExecutionStatus.COMPLETED.value,
            ExecutionStatus.PARTIALLY_COMPLETED.value,
            ExecutionStatus.FAILED.value,
        }:
            return MemoryExtractionResponse(
                extracted_count=0,
                skipped_duplicate_count=0,
                blocked_sensitive_count=0,
                blocked_untrusted_count=0,
                candidates=[],
            )

        plan = execution.plan
        tool_names = [step.tool_name for step in execution.steps]
        contains_external = any(name.startswith(_INTEGRATION_TOOL_PREFIXES) for name in tool_names)

        # Build concise summary solely from trusted plan structure and local tool names (NEVER external output payloads!)
        if plan is not None and not contains_external:
            summary_line = (
                f"Execution '{plan.summary}' ({execution.status}) used tools: {', '.join(tool_names)}."
            )
            hints = extract_structured_hints(f"{plan.user_request} {plan.summary}")
            hints["tools"] = tool_names[:12]
            hints["execution_status"] = execution.status
            self._try_store_candidate(
                db,
                category=MemoryCategory.WORKFLOW_MEMORY,
                memory_type=MemoryType.WORKFLOW,
                title=f"Execution Outcome: {plan.summary}"[:200],
                content=summary_line,
                source_type=MemorySourceType.EXECUTION,
                source_reference=f"execution:{execution.id}",
                confidence_score=0.8 if execution.status == ExecutionStatus.COMPLETED.value else 0.65,
                importance_score=0.72 if execution.status == ExecutionStatus.COMPLETED.value else 0.55,
                metadata=hints,
                temporary_ttl_seconds=temporary_ttl_seconds,
                require_approval_for_persistent=require_approval_for_persistent,
                approve_immediately=approve_immediately,
                candidates_out=candidates,
                counters=counters,
            )
        elif contains_external:
            counters["blocked_untrusted"] += 1

        if counters["extracted"] > 0:
            self._events.emit(
                EventType.MEMORY_EXTRACTED,
                extra={
                    "source": "execution",
                    "execution_id": str(execution.id),
                    "extracted_count": counters["extracted"],
                },
            )

        return MemoryExtractionResponse(
            extracted_count=counters["extracted"],
            skipped_duplicate_count=counters["skipped_duplicate"],
            blocked_sensitive_count=counters["blocked_sensitive"],
            blocked_untrusted_count=counters["blocked_untrusted"],
            candidates=candidates,
        )
