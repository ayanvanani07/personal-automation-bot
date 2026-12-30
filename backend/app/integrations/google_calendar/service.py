"""Google Calendar service enforcing timezones, conflict detection, and safe extraction."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.orchestration.context_builder import neutralize_untrusted_text
from app.core.constants import (
    IntegrationErrorCode,
    IntegrationProvider,
    IntegrationSyncStatus,
)
from app.events.event_types import EventType
from app.integrations.exceptions import IntegrationError
from app.integrations.google_calendar.client import GoogleCalendarClient
from app.integrations.google_calendar.schemas import validate_calendar_timezone
from app.integrations.integration_manager import IntegrationManager
from app.integrations.schemas import (
    CalendarCreateEventRequest,
    CalendarEventItem,
    CalendarFreeSlotItem,
    CalendarListItem,
    CalendarUpdateEventRequest,
)
from app.utils.datetime_utils import utc_now

_CAL_READ_SCOPES = (
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
)
_CAL_WRITE_SCOPES = ("https://www.googleapis.com/auth/calendar.events",)


def _parse_event_boundary(raw_obj: dict[str, Any] | None) -> tuple[str, datetime | None]:
    if not isinstance(raw_obj, dict):
        return "", None
    dt_str = str(raw_obj.get("dateTime") or raw_obj.get("date") or "").strip()
    if not dt_str:
        return "", None
    try:
        parsed = datetime.fromisoformat(dt_str)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return dt_str, parsed.astimezone(UTC)
    except ValueError:
        return dt_str, None


def _to_event_item(raw: dict[str, Any], calendar_id: str) -> CalendarEventItem:
    start_raw, _ = _parse_event_boundary(raw.get("start"))
    end_raw, _ = _parse_event_boundary(raw.get("end"))
    attendees = [
        neutralize_untrusted_text(str(att.get("email") or ""), max_chars=255)
        for att in (raw.get("attendees") or [])
        if isinstance(att, dict) and att.get("email")
    ]
    start_tz = None
    if isinstance(raw.get("start"), dict):
        start_tz = raw["start"].get("timeZone")
    return CalendarEventItem(
        id=str(raw.get("id") or ""),
        calendar_id=calendar_id,
        summary=neutralize_untrusted_text(str(raw.get("summary") or "(No title)"), max_chars=400),
        description=neutralize_untrusted_text(str(raw.get("description") or ""), max_chars=6000),
        location=neutralize_untrusted_text(str(raw.get("location") or ""), max_chars=400),
        status=str(raw.get("status") or "confirmed"),
        start_time=start_raw,
        end_time=end_raw,
        timezone=str(start_tz) if start_tz else None,
        attendees=attendees,
        recurrence=[str(r) for r in (raw.get("recurrence") or [])],
        html_link=str(raw.get("htmlLink") or "") or None,
    )


class GoogleCalendarService:
    """High-level calendar inspection, availability search, and approval-gated event mutations."""

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager
        self._client = GoogleCalendarClient(manager)

    def list_calendars(
        self,
        db: Session,
        *,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection_id=connection_id,
            any_of_scopes=_CAL_READ_SCOPES,
        )
        items = self._client.list_calendars(db, conn, token)
        calendars = [
            CalendarListItem(
                id=str(item.get("id") or ""),
                summary=neutralize_untrusted_text(str(item.get("summary") or ""), max_chars=255),
                time_zone=str(item.get("timeZone") or "UTC"),
                primary=bool(item.get("primary", False)),
                access_role=str(item.get("accessRole") or "") or None,
            ).model_dump(mode="json")
            for item in items
        ]
        return {
            "connection_id": str(conn.id),
            "account": conn.account_identifier,
            "calendars": calendars,
        }

    def list_events(
        self,
        db: Session,
        *,
        connection_id: UUID | None = None,
        calendar_id: str = "primary",
        time_min: datetime | None = None,
        time_max: datetime | None = None,
        query: str | None = None,
        max_results: int = 25,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection_id=connection_id,
            any_of_scopes=_CAL_READ_SCOPES,
        )
        effective_min = (time_min or utc_now()).astimezone(UTC).isoformat()
        effective_max = time_max.astimezone(UTC).isoformat() if time_max else None

        self._manager.events.emit(
            EventType.INTEGRATION_SYNC_STARTED,
            {
                "provider": "google_calendar",
                "connection_id": str(conn.id),
                "resource_type": "events",
            },
        )
        try:
            raw_items = self._client.list_events(
                db,
                conn,
                token,
                calendar_id=calendar_id,
                time_min=effective_min,
                time_max=effective_max,
                query=query,
                max_results=max_results,
            )
            events = [_to_event_item(item, calendar_id).model_dump(mode="json") for item in raw_items]
            self._manager.record_sync_state(
                db,
                conn,
                resource_type="events",
                status=IntegrationSyncStatus.COMPLETED,
                cursor=effective_min,
            )
            self._manager.events.emit(
                EventType.INTEGRATION_SYNC_COMPLETED,
                {
                    "provider": "google_calendar",
                    "connection_id": str(conn.id),
                    "resource_type": "events",
                    "count": len(events),
                },
            )
            return {
                "connection_id": str(conn.id),
                "account": conn.account_identifier,
                "calendar_id": calendar_id,
                "events": events,
                "total": len(events),
                "untrusted_source": True,
            }
        except Exception as exc:
            self._manager.record_sync_state(
                db,
                conn,
                resource_type="events",
                status=IntegrationSyncStatus.FAILED,
                error=str(exc),
            )
            self._manager.events.emit(
                EventType.INTEGRATION_SYNC_FAILED,
                {
                    "provider": "google_calendar",
                    "connection_id": str(conn.id),
                    "resource_type": "events",
                },
            )
            raise

    def get_event(
        self,
        db: Session,
        event_id: str,
        *,
        calendar_id: str = "primary",
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection_id=connection_id,
            any_of_scopes=_CAL_READ_SCOPES,
        )
        raw = self._client.get_event(db, conn, token, event_id, calendar_id=calendar_id)
        item = _to_event_item(raw, calendar_id)
        return {
            "connection_id": str(conn.id),
            "account": conn.account_identifier,
            "event": item.model_dump(mode="json"),
        }

    def find_free_time(
        self,
        db: Session,
        *,
        time_min: datetime,
        time_max: datetime,
        duration_minutes: int = 30,
        calendar_id: str = "primary",
        timezone_name: str = "UTC",
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        if time_max <= time_min:
            raise IntegrationError(
                IntegrationErrorCode.INVALID_REQUEST,
                "'time_max' must be strictly later than 'time_min'.",
                provider=IntegrationProvider.GOOGLE_CALENDAR.value,
            )
        tz = validate_calendar_timezone(timezone_name)
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection_id=connection_id,
            any_of_scopes=_CAL_READ_SCOPES,
        )
        win_start = (time_min if time_min.tzinfo else time_min.replace(tzinfo=tz)).astimezone(UTC)
        win_end = (time_max if time_max.tzinfo else time_max.replace(tzinfo=tz)).astimezone(UTC)

        raw_items = self._client.list_events(
            db,
            conn,
            token,
            calendar_id=calendar_id,
            time_min=win_start.isoformat(),
            time_max=win_end.isoformat(),
            max_results=100,
        )
        busy_intervals: list[tuple[datetime, datetime]] = []
        for raw in raw_items:
            if str(raw.get("status") or "").lower() == "cancelled":
                continue
            _, s_dt = _parse_event_boundary(raw.get("start"))
            _, e_dt = _parse_event_boundary(raw.get("end"))
            if s_dt is None or e_dt is None or e_dt <= s_dt:
                continue
            clamped_s = max(win_start, s_dt)
            clamped_e = min(win_end, e_dt)
            if clamped_e > clamped_s:
                busy_intervals.append((clamped_s, clamped_e))

        busy_intervals.sort(key=lambda pair: pair[0])
        merged: list[tuple[datetime, datetime]] = []
        for b_start, b_end in busy_intervals:
            if not merged or b_start > merged[-1][1]:
                merged.append((b_start, b_end))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b_end))

        min_delta = timedelta(minutes=max(5, int(duration_minutes)))
        slots: list[dict[str, Any]] = []
        cursor = win_start
        for b_start, b_end in merged:
            if b_start - cursor >= min_delta:
                slots.append(
                    CalendarFreeSlotItem(
                        start_time=cursor.astimezone(tz).isoformat(),
                        end_time=b_start.astimezone(tz).isoformat(),
                        duration_minutes=int((b_start - cursor).total_seconds() // 60),
                    ).model_dump(mode="json")
                )
            cursor = max(cursor, b_end)

        if win_end - cursor >= min_delta:
            slots.append(
                CalendarFreeSlotItem(
                    start_time=cursor.astimezone(tz).isoformat(),
                    end_time=win_end.astimezone(tz).isoformat(),
                    duration_minutes=int((win_end - cursor).total_seconds() // 60),
                ).model_dump(mode="json")
            )

        return {
            "connection_id": str(conn.id),
            "calendar_id": calendar_id,
            "timezone": tz.key,
            "requested_duration_minutes": duration_minutes,
            "free_slots": slots,
        }

    def create_event(
        self,
        db: Session,
        payload: CalendarCreateEventRequest,
    ) -> dict[str, Any]:
        tz = validate_calendar_timezone(payload.timezone)
        start_aware = (
            payload.start_time.replace(tzinfo=tz)
            if payload.start_time.tzinfo is None
            else payload.start_time
        )
        end_aware = (
            payload.end_time.replace(tzinfo=tz)
            if payload.end_time.tzinfo is None
            else payload.end_time
        )
        if end_aware <= start_aware:
            raise IntegrationError(
                IntegrationErrorCode.INVALID_REQUEST,
                "Calendar event end_time must be strictly later than start_time.",
                provider=IntegrationProvider.GOOGLE_CALENDAR.value,
            )

        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection_id=payload.connection_id,
            any_of_scopes=_CAL_WRITE_SCOPES,
        )
        self._manager.reserve_idempotency_key(
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection_id=conn.id,
            operation="create_event",
            idempotency_key=payload.idempotency_key,
            db=db,
        )

        if payload.check_conflicts:
            existing = self._client.list_events(
                db,
                conn,
                token,
                calendar_id=payload.calendar_id,
                time_min=start_aware.astimezone(UTC).isoformat(),
                time_max=end_aware.astimezone(UTC).isoformat(),
                max_results=10,
            )
            conflicts = [
                str(ev.get("summary") or ev.get("id") or "Untitled event")
                for ev in existing
                if str(ev.get("status") or "").lower() != "cancelled"
            ]
            if conflicts:
                raise IntegrationError(
                    IntegrationErrorCode.DUPLICATE_OPERATION_PREVENTED,
                    f"Calendar conflict detected with existing event(s): {', '.join(conflicts[:3])}.",
                    provider=IntegrationProvider.GOOGLE_CALENDAR.value,
                    details={"conflicting_events": conflicts[:5]},
                )

        body: dict[str, Any] = {
            "summary": payload.summary.strip(),
            "start": {"dateTime": start_aware.astimezone(tz).isoformat(), "timeZone": tz.key},
            "end": {"dateTime": end_aware.astimezone(tz).isoformat(), "timeZone": tz.key},
        }
        if payload.description is not None:
            body["description"] = payload.description
        if payload.location is not None:
            body["location"] = payload.location
        if payload.attendees:
            body["attendees"] = [{"email": email.strip()} for email in payload.attendees if email.strip()]
        if payload.recurrence:
            body["recurrence"] = list(payload.recurrence)
        if payload.reminder_minutes is not None:
            body["reminders"] = {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": payload.reminder_minutes}],
            }

        created = self._client.create_event(
            db,
            conn,
            token,
            calendar_id=payload.calendar_id,
            body=body,
        )
        return {
            "connection_id": str(conn.id),
            "created": True,
            "event": _to_event_item(created, payload.calendar_id).model_dump(mode="json"),
        }

    def update_event(
        self,
        db: Session,
        event_id: str,
        payload: CalendarUpdateEventRequest,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection_id=payload.connection_id,
            any_of_scopes=_CAL_WRITE_SCOPES,
        )
        body: dict[str, Any] = {}
        tz = validate_calendar_timezone(payload.timezone) if payload.timezone else validate_calendar_timezone("UTC")
        if payload.summary is not None:
            body["summary"] = payload.summary.strip()
        if payload.description is not None:
            body["description"] = payload.description
        if payload.location is not None:
            body["location"] = payload.location
        if payload.status is not None:
            body["status"] = payload.status
        if payload.start_time is not None:
            s_aware = (
                payload.start_time.replace(tzinfo=tz)
                if payload.start_time.tzinfo is None
                else payload.start_time
            )
            body["start"] = {"dateTime": s_aware.astimezone(tz).isoformat(), "timeZone": tz.key}
        if payload.end_time is not None:
            e_aware = (
                payload.end_time.replace(tzinfo=tz)
                if payload.end_time.tzinfo is None
                else payload.end_time
            )
            body["end"] = {"dateTime": e_aware.astimezone(tz).isoformat(), "timeZone": tz.key}
        if payload.attendees is not None:
            body["attendees"] = [{"email": email.strip()} for email in payload.attendees if email.strip()]
        if payload.recurrence is not None:
            body["recurrence"] = list(payload.recurrence)

        if not body:
            raise IntegrationError(
                IntegrationErrorCode.INVALID_REQUEST,
                "Provide at least one calendar event field to update.",
                provider=IntegrationProvider.GOOGLE_CALENDAR.value,
            )

        updated = self._client.patch_event(
            db,
            conn,
            token,
            calendar_id=payload.calendar_id,
            event_id=event_id,
            body=body,
        )
        return {
            "connection_id": str(conn.id),
            "updated": True,
            "event": _to_event_item(updated, payload.calendar_id).model_dump(mode="json"),
        }

    def delete_event(
        self,
        db: Session,
        event_id: str,
        *,
        calendar_id: str = "primary",
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GOOGLE_CALENDAR,
            connection_id=connection_id,
            any_of_scopes=_CAL_WRITE_SCOPES,
        )
        self._client.delete_event(
            db,
            conn,
            token,
            calendar_id=calendar_id,
            event_id=event_id,
        )
        return {
            "connection_id": str(conn.id),
            "calendar_id": calendar_id,
            "event_id": event_id,
            "deleted": True,
        }
