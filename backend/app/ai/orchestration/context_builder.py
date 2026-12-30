"""Bounded conversation context assembly with injection-boundary sanitization."""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.exceptions import sanitize_ai_error_text
from app.ai.orchestration.conversation_manager import OrchestrationConversationManager
from app.ai.orchestration.exceptions import AIOrchestrationError
from app.ai.orchestration.ports import MemoryContextPort, WorkflowContextPort
from app.ai.orchestration.schemas import ConversationContextSnapshot, ToolSummaryForAI
from app.ai.orchestration.tool_discovery import ToolDiscoveryService
from app.ai.provider_manager import AIProviderManager
from app.core.constants import OrchestrationErrorCode, OrchestrationIntent
from app.core.exceptions import NotFoundError
from app.core.security import sanitize_payload_for_audit, strip_prompt_delimiter_tags
from app.services import task_service

MAX_HISTORY_MESSAGES = 12
MAX_MESSAGE_CHARS = 2000
MAX_TOTAL_HISTORY_CHARS = 10000
MAX_MEMORY_CONTEXT_ITEMS = 6
MAX_WORKFLOW_CONTEXT_ITEMS = 4


def neutralize_untrusted_text(raw_text: str, *, max_chars: int = MAX_MESSAGE_CHARS) -> str:
    """Redact credentials, strip fake delimiter tags, and bound untrusted data strings."""
    cleaned = sanitize_ai_error_text(raw_text).strip()
    cleaned = strip_prompt_delimiter_tags(cleaned)
    if len(cleaned) > max_chars:
        cleaned = f"{cleaned[: max_chars - 3]}..."
    return cleaned


class ContextBuilder:
    """Build bounded, sanitized prompt contexts from conversations, tools, memory, and workflows."""

    def __init__(
        self,
        *,
        conversation_manager: OrchestrationConversationManager,
        tool_discovery: ToolDiscoveryService,
        provider_manager: AIProviderManager,
        memory_port: MemoryContextPort | None = None,
        workflow_port: WorkflowContextPort | None = None,
    ) -> None:
        self._conversations = conversation_manager
        self._tools = tool_discovery
        self._providers = provider_manager
        self._memory_port = memory_port
        self._workflow_port = workflow_port

    def build(
        self,
        db: Session,
        *,
        conversation_id: UUID | None = None,
        task_id: UUID | None = None,
        tools_override: list[ToolSummaryForAI] | None = None,
        provider_id_override: str | None = None,
        model_id_override: str | None = None,
        query_text: str | None = None,
        intent_hint: OrchestrationIntent | None = None,
    ) -> ConversationContextSnapshot:
        """Assemble bounded history, collected parameters, optional task info, and tool schemas."""
        recent_messages: list[dict[str, str]] = []
        collected_parameters: dict[str, Any] = {}
        pending_question: str | None = None
        history_truncated = False

        if conversation_id is not None:
            raw_messages, history_truncated = self._conversations.fetch_recent_messages(
                db,
                conversation_id,
                limit=MAX_HISTORY_MESSAGES,
            )

            running_chars = 0
            selected_reverse: list[dict[str, str]] = []
            for msg in reversed(raw_messages):
                safe_content = neutralize_untrusted_text(msg.content)
                if running_chars + len(safe_content) > MAX_TOTAL_HISTORY_CHARS:
                    history_truncated = True
                    continue
                running_chars += len(safe_content)
                selected_reverse.append({"role": str(msg.role), "content": safe_content})
            recent_messages = list(reversed(selected_reverse))

            latest_plan = self._conversations.get_latest_plan_for_conversation(db, conversation_id)
            if latest_plan is not None:
                if isinstance(latest_plan.collected_parameters, dict):
                    collected_parameters = sanitize_payload_for_audit(
                        latest_plan.collected_parameters
                    )
                if latest_plan.requires_clarification and latest_plan.clarification_question:
                    pending_question = neutralize_untrusted_text(
                        latest_plan.clarification_question,
                        max_chars=500,
                    )

        active_task: dict[str, Any] | None = None
        if task_id is not None:
            try:
                task = task_service.get_task_with_steps(db, task_id)
            except NotFoundError as exc:
                raise AIOrchestrationError(
                    OrchestrationErrorCode.CONTEXT_BUILD_FAILED,
                    f"Referenced task '{task_id}' was not found.",
                    details={"task_id": str(task_id)},
                ) from exc
            active_task = {
                "id": str(task.id),
                "title": neutralize_untrusted_text(task.title, max_chars=255),
                "status": str(task.status),
                "steps_count": len(task.steps),
            }

        tools = (
            tools_override
            if tools_override is not None
            else self._tools.list_tool_summaries(db, include_disabled=False)
        )

        active_provider = (
            provider_id_override.strip().lower()
            if provider_id_override and provider_id_override.strip()
            else self._providers.get_selected_provider_id(db)
        )
        active_model = (
            model_id_override.strip()
            if model_id_override and model_id_override.strip()
            else self._providers.get_selected_model_id(db, active_provider)
        )

        effective_query = (query_text or "").strip()
        if not effective_query and recent_messages:
            effective_query = recent_messages[-1].get("content", "")

        memory_context: list[dict[str, Any]] = []
        if self._memory_port is not None:
            raw_mem = self._memory_port.get_relevant_memories(
                db,
                query=effective_query,
                intent=intent_hint,
            )
            for entry in raw_mem[:MAX_MEMORY_CONTEXT_ITEMS]:
                memory_context.append(
                    {
                        "category": str(entry.get("category") or ""),
                        "title": neutralize_untrusted_text(str(entry.get("title") or ""), max_chars=160),
                        "content": neutralize_untrusted_text(str(entry.get("content") or ""), max_chars=500),
                        "source_type": str(entry.get("source_type") or ""),
                        "untrusted_source": bool(entry.get("untrusted_source", False)),
                    }
                )

        workflow_context: list[dict[str, Any]] = []
        if self._workflow_port is not None and effective_query:
            raw_wf = self._workflow_port.get_relevant_workflows(db, query=effective_query)
            for entry in raw_wf[:MAX_WORKFLOW_CONTEXT_ITEMS]:
                workflow_context.append(
                    {
                        "name": neutralize_untrusted_text(str(entry.get("name") or ""), max_chars=160),
                        "description": neutralize_untrusted_text(
                            str(entry.get("description") or ""), max_chars=240
                        ),
                        "tools": list(entry.get("tools") or [])[:8],
                        "success_rate": float(entry.get("success_rate") or 0.0),
                    }
                )

        return ConversationContextSnapshot(
            conversation_id=conversation_id,
            recent_messages=recent_messages,
            collected_parameters=collected_parameters,
            pending_clarification_question=pending_question,
            active_task=active_task,
            available_tools=tools,
            memory_context=memory_context,
            workflow_context=workflow_context,
            active_provider_id=active_provider,
            active_model_id=active_model,
            history_truncated=history_truncated,
        )
