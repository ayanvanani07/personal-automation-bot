"""Approval workflow API endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_db_session,
    get_event_manager,
    get_pagination_params,
)
from app.core.constants import ApprovalStatus
from app.events.event_manager import EventManager
from app.schemas.approval import (
    ApprovalCreate,
    ApprovalRejectRequest,
    ApprovalResponse,
)
from app.schemas.common import PaginatedResponse, PaginationParams
from app.services import approval_service

router = APIRouter()


@router.get("", response_model=PaginatedResponse[ApprovalResponse], summary="List approvals")
def list_approvals(
    db: Annotated[Session, Depends(get_db_session)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    approval_status: Annotated[ApprovalStatus | None, Query(alias="status")] = None,
    task_id: UUID | None = None,
) -> PaginatedResponse[ApprovalResponse]:
    """List approval records with optional status and task filters."""
    items, total = approval_service.list_approvals(
        db,
        status=approval_status,
        task_id=task_id,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[ApprovalResponse](
        items=[ApprovalResponse.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "",
    response_model=ApprovalResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create approval request",
)
def create_approval(
    payload: ApprovalCreate,
    db: Annotated[Session, Depends(get_db_session)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> ApprovalResponse:
    """Create a pending approval record capturing the requested operation snapshot."""
    approval = approval_service.create_approval_request(
        db,
        payload,
        event_manager=event_manager,
    )
    return ApprovalResponse.model_validate(approval)


@router.get("/{approval_id}", response_model=ApprovalResponse, summary="Get approval")
def get_approval(
    approval_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
) -> ApprovalResponse:
    """Retrieve a single approval record by ID."""
    approval = approval_service.get_approval(db, approval_id)
    return ApprovalResponse.model_validate(approval)


@router.post(
    "/{approval_id}/approve",
    response_model=ApprovalResponse,
    summary="Approve pending request",
)
def approve_request(
    approval_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
) -> ApprovalResponse:
    """Approve a pending operation request."""
    approval = approval_service.approve_request(db, approval_id, event_manager=event_manager)
    return ApprovalResponse.model_validate(approval)


@router.post(
    "/{approval_id}/reject",
    response_model=ApprovalResponse,
    summary="Reject pending request",
)
def reject_request(
    approval_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    event_manager: Annotated[EventManager, Depends(get_event_manager)],
    payload: ApprovalRejectRequest | None = None,
) -> ApprovalResponse:
    """Reject a pending operation request with an optional reason."""
    approval = approval_service.reject_request(
        db,
        approval_id,
        reason=payload.reason if payload else None,
        event_manager=event_manager,
    )
    return ApprovalResponse.model_validate(approval)
