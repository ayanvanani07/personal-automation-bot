"""API endpoints for free-tier AI provider management, models, config, and test inference."""

import json
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.ai import AIProviderError, AIProviderManager
from app.ai.models import AIStreamChunk
from app.ai.orchestration import AIOrchestrator
from app.ai.orchestration.schemas import (
    AIPlanResponse,
    ChatOrchestrationRequest,
    ChatOrchestrationResponse,
    ContinueConversationRequest,
    PlanRequest,
    PlanValidationResponse,
    UnderstandRequest,
    UnderstandResponse,
)
from app.ai.schemas import (
    AIConfigurationResponse,
    AIConfigurationUpdateRequest,
    AIConnectionTestResponse,
    AIGenerateRequest,
    AIGenerateResponse,
    AIModelsListResponse,
    AIOllamaModelPullRequest,
    AIOllamaModelPullResponse,
    AIProviderPatchRequest,
    AIProviderStatusResponse,
)
from app.ai.services import (
    ai_service,
    connection_service,
    model_service,
    provider_status_service,
)
from app.api.dependencies import (
    get_ai_orchestrator,
    get_ai_provider_manager,
    get_db_session,
    get_event_manager,
    get_pagination_params,
)
from app.core.constants import AIPlanStatus
from app.events.event_manager import EventManager
from app.schemas.common import PaginatedResponse, PaginationParams

router = APIRouter()


@router.get(
    "/providers",
    response_model=list[AIProviderStatusResponse],
    summary="List registered free AI providers",
)
def list_providers(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
) -> list[AIProviderStatusResponse]:
    """List supported providers with zero-cost eligibility, capability, and probe status."""
    return provider_status_service.list_providers(db, manager)


@router.get(
    "/providers/{provider_id}",
    response_model=AIProviderStatusResponse,
    summary="Get AI provider details",
)
def get_provider(
    provider_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
) -> AIProviderStatusResponse:
    """Retrieve configuration and eligibility metadata for a single provider."""
    return provider_status_service.get_provider_status(db, manager, provider_id)


@router.patch(
    "/providers/{provider_id}",
    response_model=AIProviderStatusResponse,
    summary="Update AI provider configuration or credential",
)
def patch_provider(
    provider_id: str,
    payload: AIProviderPatchRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> AIProviderStatusResponse:
    """Enable/disable a provider, update safe endpoint config, or manage encrypted API key."""
    return provider_status_service.update_provider(
        db,
        manager,
        provider_id,
        payload,
        event_manager=event_manager,
    )


@router.get(
    "/providers/{provider_id}/status",
    response_model=AIProviderStatusResponse,
    summary="Get provider connection and quota status",
)
def get_provider_status(
    provider_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
) -> AIProviderStatusResponse:
    """Retrieve persisted provider connectivity and free-tier status."""
    return provider_status_service.get_provider_status(db, manager, provider_id)


@router.post(
    "/providers/{provider_id}/test-connection",
    response_model=AIConnectionTestResponse,
    summary="Test live connection to an AI provider",
)
async def test_provider_connection(
    provider_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> AIConnectionTestResponse:
    """Probe real provider connectivity and record actual status without faking Connected."""
    return await connection_service.test_provider_connection(
        db,
        manager,
        provider_id,
        event_manager=event_manager,
    )


@router.post(
    "/providers/{provider_id}/disconnect",
    response_model=AIProviderStatusResponse,
    summary="Disconnect an AI provider and purge any stored API key",
)
def disconnect_provider(
    provider_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> AIProviderStatusResponse:
    """Disconnect a provider cleanly and delete any stored encrypted API key."""
    return provider_status_service.disconnect_provider(
        db,
        manager,
        provider_id,
        event_manager=event_manager,
    )


@router.get(
    "/models",
    response_model=AIModelsListResponse,
    summary="Discover models for the active or requested AI provider",
)
async def list_models(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
    provider_id: Annotated[str | None, Query(max_length=64)] = None,
) -> AIModelsListResponse:
    """Discover installed/eligible free models plus local hardware recommendations."""
    return await model_service.discover_models(
        db,
        manager,
        provider_id=provider_id,
        event_manager=event_manager,
    )


@router.get(
    "/providers/{provider_id}/models",
    response_model=AIModelsListResponse,
    summary="Discover models for a specific AI provider",
)
async def list_provider_models(
    provider_id: str,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> AIModelsListResponse:
    """Discover available models for the named provider."""
    return await model_service.discover_models(
        db,
        manager,
        provider_id=provider_id,
        event_manager=event_manager,
    )


@router.post(
    "/providers/{provider_id}/models/pull",
    response_model=AIOllamaModelPullResponse,
    summary="Download a local Ollama model with explicit confirmation",
)
async def pull_provider_model(
    provider_id: str,
    payload: AIOllamaModelPullRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> AIOllamaModelPullResponse:
    """Initiate a local Ollama model pull only when confirm_download=true."""
    return await model_service.pull_local_model(
        db,
        manager,
        provider_id=provider_id,
        model_id=payload.model,
        confirm_download=payload.confirm_download,
        event_manager=event_manager,
    )


@router.get(
    "/configuration",
    response_model=AIConfigurationResponse,
    summary="Get active AI configuration and zero-cost policy status",
)
def get_configuration(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
) -> AIConfigurationResponse:
    """Return active provider, selected model, timeout defaults, and policy state."""
    return provider_status_service.get_configuration(db, manager)


@router.put(
    "/configuration",
    response_model=AIConfigurationResponse,
    summary="Update active AI provider selection and defaults",
)
def put_configuration(
    payload: AIConfigurationUpdateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> AIConfigurationResponse:
    """Switch active provider/model or update non-secret inference preferences."""
    return provider_status_service.update_configuration(
        db,
        manager,
        payload,
        event_manager=event_manager,
    )


@router.post(
    "/generate",
    response_model=AIGenerateResponse,
    summary="Test text or structured JSON generation on the selected provider",
)
async def generate(
    payload: AIGenerateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> AIGenerateResponse:
    """Execute a provider-agnostic test generation request without paid fallback."""
    return await ai_service.generate_response(
        db,
        manager,
        payload,
        event_manager=event_manager,
    )


@router.post(
    "/generate/stream",
    summary="Stream normalized AI generation chunks via Server-Sent Events",
)
async def generate_stream(
    payload: AIGenerateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[AIProviderManager, Depends(get_ai_provider_manager)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> StreamingResponse:
    """Stream normalized inference chunks as SSE events cleanly without paid fallback."""
    iterator = await ai_service.prepare_and_stream_response(
        db,
        manager,
        payload,
        event_manager=event_manager,
    )

    async def _sse_stream(chunks: AsyncIterator[AIStreamChunk]) -> AsyncIterator[str]:
        try:
            async for chunk in chunks:
                frame: dict[str, object] = {
                    "type": "chunk",
                    "provider_id": chunk.provider_id,
                    "model": chunk.model,
                    "delta": chunk.delta,
                    "done": chunk.done,
                    "finish_reason": chunk.finish_reason,
                }
                if chunk.usage is not None:
                    frame["usage"] = {
                        "prompt_tokens": chunk.usage.prompt_tokens,
                        "completion_tokens": chunk.usage.completion_tokens,
                        "total_tokens": chunk.usage.total_tokens,
                    }
                yield f"data: {json.dumps(frame)}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        except AIProviderError as exc:
            err_frame = {
                "type": "error",
                "error": exc.error_code,
                "message": exc.message,
                "provider_id": exc.provider_id,
            }
            yield f"data: {json.dumps(err_frame)}\n\n"

    return StreamingResponse(
        _sse_stream(iterator),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/understand",
    response_model=UnderstandResponse,
    summary="Classify natural-language user intent and discover relevant tools",
)
async def understand_request(
    payload: UnderstandRequest,
    db: Annotated[Session, Depends(get_db_session)],
    orchestrator: Annotated[AIOrchestrator, Depends(get_ai_orchestrator)],
) -> UnderstandResponse:
    """Classify user intent, extract entities, and detect missing clarification details."""
    return await orchestrator.understand(db, payload)


@router.post(
    "/plan",
    response_model=AIPlanResponse,
    summary="Generate and validate a structured AI automation plan without executing tools",
)
async def create_plan(
    payload: PlanRequest,
    db: Annotated[Session, Depends(get_db_session)],
    orchestrator: Annotated[AIOrchestrator, Depends(get_ai_orchestrator)],
) -> AIPlanResponse:
    """Generate a structured plan and evaluate every step via RiskClassifier and PolicyEngine."""
    return await orchestrator.generate_plan(db, payload)


@router.post(
    "/chat",
    response_model=ChatOrchestrationResponse,
    summary="Process natural-language assistant chat, clarification, and validated planning",
)
async def chat_with_assistant(
    payload: ChatOrchestrationRequest,
    db: Annotated[Session, Depends(get_db_session)],
    orchestrator: Annotated[AIOrchestrator, Depends(get_ai_orchestrator)],
) -> ChatOrchestrationResponse:
    """Persist user message, understand intent, propose/validate any plan, and reply."""
    return await orchestrator.chat(db, payload)


@router.post(
    "/conversations/{conversation_id}/continue",
    response_model=ChatOrchestrationResponse,
    summary="Continue an existing conversation or answer a clarification question",
)
async def continue_conversation(
    conversation_id: UUID,
    payload: ContinueConversationRequest,
    db: Annotated[Session, Depends(get_db_session)],
    orchestrator: Annotated[AIOrchestrator, Depends(get_ai_orchestrator)],
) -> ChatOrchestrationResponse:
    """Continue conversation context and refine clarifications/plans cleanly."""
    return await orchestrator.continue_conversation(db, conversation_id, payload)


@router.get(
    "/plans",
    response_model=PaginatedResponse[AIPlanResponse],
    summary="List persisted structured AI plans",
)
def list_plans(
    db: Annotated[Session, Depends(get_db_session)],
    orchestrator: Annotated[AIOrchestrator, Depends(get_ai_orchestrator)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    conversation_id: Annotated[UUID | None, Query()] = None,
    plan_status: Annotated[AIPlanStatus | None, Query(alias="status")] = None,
) -> PaginatedResponse[AIPlanResponse]:
    """Retrieve persisted plans ordered newest-first with optional filters."""
    items, total = orchestrator.list_plans(
        db,
        conversation_id=conversation_id,
        status=plan_status,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[AIPlanResponse](
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/plans/{plan_id}",
    response_model=AIPlanResponse,
    summary="Get a persisted structured AI plan by ID",
)
def get_plan(
    plan_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    orchestrator: Annotated[AIOrchestrator, Depends(get_ai_orchestrator)],
) -> AIPlanResponse:
    """Retrieve a structured AI plan along with ordered validated steps."""
    return orchestrator.get_plan(db, plan_id)


@router.post(
    "/plans/{plan_id}/validate",
    response_model=PlanValidationResponse,
    summary="Re-validate an existing AI plan against live ToolRegistry and security policies",
)
def validate_plan(
    plan_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    orchestrator: Annotated[AIOrchestrator, Depends(get_ai_orchestrator)],
) -> PlanValidationResponse:
    """Deterministically re-validate plan steps, schemas, dependencies, risks, and policies."""
    return orchestrator.validate_plan(db, plan_id)


@router.post(
    "/plans/{plan_id}/cancel",
    response_model=AIPlanResponse,
    summary="Cancel a proposed or validated AI plan",
)
def cancel_plan(
    plan_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    orchestrator: Annotated[AIOrchestrator, Depends(get_ai_orchestrator)],
) -> AIPlanResponse:
    """Mark a structured plan as cancelled cleanly."""
    return orchestrator.cancel_plan(db, plan_id)
