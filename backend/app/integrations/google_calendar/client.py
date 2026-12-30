"""Official Google Calendar REST API v3 client routed through IntegrationManager."""

from typing import Any
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core.constants import IntegrationProvider
from app.integrations.google_calendar.schemas import validate_calendar_identifier
from app.integrations.integration_config import CALENDAR_API_BASE_URL
from app.integrations.integration_manager import IntegrationManager
from app.models.integration import IntegrationConnection


class GoogleCalendarClient:
    """Official Google Calendar v3 HTTP API wrapper."""

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager

    def list_calendars(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
    ) -> list[dict[str, Any]]:
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection=connection,
            access_token=token,
            transport_key="google_calendar",
            base_url=CALENDAR_API_BASE_URL,
            method="GET",
            path="/users/me/calendarList",
            idempotent=True,
        )
        return list((resp.json() or {}).get("items") or [])

    def get_calendar(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        calendar_id: str = "primary",
    ) -> dict[str, Any]:
        cid = quote(validate_calendar_identifier(calendar_id, field_name="calendar_id"), safe="")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection=connection,
            access_token=token,
            transport_key="google_calendar",
            base_url=CALENDAR_API_BASE_URL,
            method="GET",
            path=f"/calendars/{cid}",
            idempotent=True,
        )
        return dict(resp.json())

    def list_events(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        *,
        calendar_id: str = "primary",
        time_min: str | None = None,
        time_max: str | None = None,
        query: str | None = None,
        max_results: int = 25,
    ) -> list[dict[str, Any]]:
        cid = quote(validate_calendar_identifier(calendar_id, field_name="calendar_id"), safe="")
        params: dict[str, Any] = {
            "maxResults": max(1, min(100, int(max_results))),
            "singleEvents": "true",
            "orderBy": "startTime",
        }
        if time_min:
            params["timeMin"] = time_min
        if time_max:
            params["timeMax"] = time_max
        if query and query.strip():
            params["q"] = query.strip()
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection=connection,
            access_token=token,
            transport_key="google_calendar",
            base_url=CALENDAR_API_BASE_URL,
            method="GET",
            path=f"/calendars/{cid}/events",
            params=params,
            idempotent=True,
        )
        return list((resp.json() or {}).get("items") or [])

    def get_event(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        event_id: str,
        *,
        calendar_id: str = "primary",
    ) -> dict[str, Any]:
        cid = quote(validate_calendar_identifier(calendar_id, field_name="calendar_id"), safe="")
        eid = quote(validate_calendar_identifier(event_id, field_name="event_id"), safe="")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection=connection,
            access_token=token,
            transport_key="google_calendar",
            base_url=CALENDAR_API_BASE_URL,
            method="GET",
            path=f"/calendars/{cid}/events/{eid}",
            idempotent=True,
        )
        return dict(resp.json())

    def create_event(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        *,
        calendar_id: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        cid = quote(validate_calendar_identifier(calendar_id, field_name="calendar_id"), safe="")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection=connection,
            access_token=token,
            transport_key="google_calendar",
            base_url=CALENDAR_API_BASE_URL,
            method="POST",
            path=f"/calendars/{cid}/events",
            json_body=body,
            idempotent=False,
        )
        return dict(resp.json())

    def patch_event(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        *,
        calendar_id: str,
        event_id: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        cid = quote(validate_calendar_identifier(calendar_id, field_name="calendar_id"), safe="")
        eid = quote(validate_calendar_identifier(event_id, field_name="event_id"), safe="")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection=connection,
            access_token=token,
            transport_key="google_calendar",
            base_url=CALENDAR_API_BASE_URL,
            method="PATCH",
            path=f"/calendars/{cid}/events/{eid}",
            json_body=body,
            idempotent=False,
        )
        return dict(resp.json())

    def delete_event(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        *,
        calendar_id: str,
        event_id: str,
    ) -> None:
        cid = quote(validate_calendar_identifier(calendar_id, field_name="calendar_id"), safe="")
        eid = quote(validate_calendar_identifier(event_id, field_name="event_id"), safe="")
        self._manager.request_api(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection=connection,
            access_token=token,
            transport_key="google_calendar",
            base_url=CALENDAR_API_BASE_URL,
            method="DELETE",
            path=f"/calendars/{cid}/events/{eid}",
            idempotent=False,
        )
