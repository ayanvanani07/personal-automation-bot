"""Gmail business logic with untrusted-content neutralization, scoping, and sync tracking."""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.orchestration.context_builder import neutralize_untrusted_text
from app.core.constants import IntegrationProvider, IntegrationSyncStatus
from app.events.event_types import EventType
from app.integrations.gmail.client import (
    GmailClient,
    decode_base64url_utf8,
    encode_rfc2822_base64url,
)
from app.integrations.gmail.schemas import validate_gmail_identifier
from app.integrations.integration_manager import IntegrationManager
from app.integrations.schemas import (
    GmailAttachmentMetadata,
    GmailCreateDraftRequest,
    GmailMessageDetail,
    GmailMessageSummary,
    GmailSendMessageRequest,
)

_GMAIL_READ_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.modify",
)
_GMAIL_MODIFY_SCOPES = ("https://www.googleapis.com/auth/gmail.modify",)
_GMAIL_DRAFT_SCOPES = (
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.modify",
)
_GMAIL_SEND_SCOPES = (
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.modify",
)


def _header_map(payload: dict[str, Any] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    if not isinstance(payload, dict):
        return result
    for header in payload.get("headers") or []:
        if isinstance(header, dict) and header.get("name"):
            result[str(header["name"]).lower()] = str(header.get("value") or "")
    return result


def _extract_parts(
    part: dict[str, Any] | None,
    *,
    plain_parts: list[str],
    html_parts: list[str],
    attachments: list[GmailAttachmentMetadata],
) -> None:
    if not isinstance(part, dict):
        return
    mime = str(part.get("mimeType") or "").lower()
    filename = str(part.get("filename") or "").strip()
    body = part.get("body") if isinstance(part.get("body"), dict) else {}

    if filename:
        attachments.append(
            GmailAttachmentMetadata(
                attachment_id=str(body.get("attachmentId") or "") or None,
                filename=neutralize_untrusted_text(filename, max_chars=255),
                mime_type=mime or "application/octet-stream",
                size_bytes=int(body.get("size") or 0),
            )
        )
    elif mime == "text/plain" and body.get("data"):
        plain_parts.append(decode_base64url_utf8(str(body["data"])))
    elif mime == "text/html" and body.get("data"):
        html_parts.append(decode_base64url_utf8(str(body["data"])))

    for child in part.get("parts") or []:
        if isinstance(child, dict):
            _extract_parts(
                child,
                plain_parts=plain_parts,
                html_parts=html_parts,
                attachments=attachments,
            )


def _to_summary(raw: dict[str, Any]) -> GmailMessageSummary:
    labels = [str(lbl) for lbl in (raw.get("labelIds") or [])]
    headers = _header_map(raw.get("payload"))
    return GmailMessageSummary(
        id=str(raw.get("id") or ""),
        thread_id=str(raw.get("threadId") or raw.get("id") or ""),
        label_ids=labels,
        subject=neutralize_untrusted_text(headers.get("subject", ""), max_chars=400),
        sender=neutralize_untrusted_text(headers.get("from", ""), max_chars=300),
        snippet=neutralize_untrusted_text(str(raw.get("snippet") or ""), max_chars=500),
        date_header=neutralize_untrusted_text(headers["date"], max_chars=120)
        if headers.get("date")
        else None,
        is_unread="UNREAD" in labels,
        is_starred="STARRED" in labels,
        untrusted_source=True,
    )


def _to_detail(raw: dict[str, Any]) -> GmailMessageDetail:
    summary = _to_summary(raw)
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}
    headers = _header_map(payload)
    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[GmailAttachmentMetadata] = []
    _extract_parts(
        payload,
        plain_parts=plain_parts,
        html_parts=html_parts,
        attachments=attachments,
    )

    body_text = neutralize_untrusted_text("\n".join(plain_parts), max_chars=12_000)
    body_html = (
        neutralize_untrusted_text("\n".join(html_parts), max_chars=12_000)
        if html_parts
        else None
    )
    to_list = [
        neutralize_untrusted_text(addr.strip(), max_chars=255)
        for addr in headers.get("to", "").split(",")
        if addr.strip()
    ]
    cc_list = [
        neutralize_untrusted_text(addr.strip(), max_chars=255)
        for addr in headers.get("cc", "").split(",")
        if addr.strip()
    ]
    return GmailMessageDetail(
        **summary.model_dump(),
        recipients=to_list,
        cc=cc_list,
        body_text=body_text,
        body_html=body_html,
        attachments=attachments[:30],
    )


class GmailService:
    """High-level Gmail operations enforcing account ownership, neutralization, and sync state."""

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager
        self._client = GmailClient(manager)

    def list_messages(
        self,
        db: Session,
        *,
        connection_id: UUID | None = None,
        query: str | None = None,
        label_ids: list[str] | None = None,
        unread_only: bool = False,
        max_results: int = 20,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GMAIL,
            connection_id=connection_id,
            any_of_scopes=_GMAIL_READ_SCOPES,
        )
        effective_labels = list(label_ids or [])
        if unread_only and "UNREAD" not in effective_labels:
            effective_labels.append("UNREAD")

        self._manager.events.emit(
            EventType.INTEGRATION_SYNC_STARTED,
            {"provider": "gmail", "connection_id": str(conn.id), "resource_type": "messages"},
        )
        try:
            listing = self._client.list_messages(
                db,
                conn,
                token,
                query=query,
                label_ids=effective_labels or None,
                max_results=max_results,
            )
            refs = list(listing.get("messages") or [])[:max_results]
            summaries: list[dict[str, Any]] = []
            for ref in refs:
                msg_id = str(ref.get("id") or "").strip()
                if not msg_id:
                    continue
                detail = self._client.get_message(db, conn, token, msg_id, fmt="metadata")
                summaries.append(_to_summary(detail).model_dump(mode="json"))

            self._manager.record_sync_state(
                db,
                conn,
                resource_type="messages",
                status=IntegrationSyncStatus.COMPLETED,
                cursor=str(listing.get("nextPageToken") or "") or None,
            )
            self._manager.events.emit(
                EventType.INTEGRATION_SYNC_COMPLETED,
                {
                    "provider": "gmail",
                    "connection_id": str(conn.id),
                    "resource_type": "messages",
                    "count": len(summaries),
                },
            )
            return {
                "connection_id": str(conn.id),
                "account": conn.account_identifier,
                "messages": summaries,
                "total": len(summaries),
                "next_page_token": listing.get("nextPageToken"),
                "untrusted_source": True,
            }
        except Exception as exc:
            self._manager.record_sync_state(
                db,
                conn,
                resource_type="messages",
                status=IntegrationSyncStatus.FAILED,
                error=str(exc),
            )
            self._manager.events.emit(
                EventType.INTEGRATION_SYNC_FAILED,
                {"provider": "gmail", "connection_id": str(conn.id), "resource_type": "messages"},
            )
            raise

    def get_message(
        self,
        db: Session,
        message_id: str,
        *,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GMAIL,
            connection_id=connection_id,
            any_of_scopes=_GMAIL_READ_SCOPES,
        )
        raw = self._client.get_message(db, conn, token, message_id, fmt="full")
        detail = _to_detail(raw)
        return {
            "connection_id": str(conn.id),
            "account": conn.account_identifier,
            "message": detail.model_dump(mode="json"),
        }

    def get_thread(
        self,
        db: Session,
        thread_id: str,
        *,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GMAIL,
            connection_id=connection_id,
            any_of_scopes=_GMAIL_READ_SCOPES,
        )
        raw_thread = self._client.get_thread(db, conn, token, thread_id)
        msgs = [_to_detail(m).model_dump(mode="json") for m in (raw_thread.get("messages") or [])]
        return {
            "connection_id": str(conn.id),
            "account": conn.account_identifier,
            "thread_id": str(raw_thread.get("id") or thread_id),
            "messages": msgs,
            "untrusted_source": True,
        }

    def list_labels(
        self,
        db: Session,
        *,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GMAIL,
            connection_id=connection_id,
            any_of_scopes=_GMAIL_READ_SCOPES,
        )
        labels = self._client.list_labels(db, conn, token)
        return {
            "connection_id": str(conn.id),
            "account": conn.account_identifier,
            "labels": [
                {
                    "id": str(item.get("id") or ""),
                    "name": neutralize_untrusted_text(str(item.get("name") or ""), max_chars=120),
                    "type": str(item.get("type") or "user"),
                }
                for item in labels
            ],
        }

    def modify_labels(
        self,
        db: Session,
        message_id: str,
        *,
        connection_id: UUID | None = None,
        add_labels: list[str] | None = None,
        remove_labels: list[str] | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GMAIL,
            connection_id=connection_id,
            any_of_scopes=_GMAIL_MODIFY_SCOPES,
        )
        res = self._client.modify_message(
            db,
            conn,
            token,
            message_id,
            add_label_ids=add_labels,
            remove_label_ids=remove_labels,
        )
        return {
            "connection_id": str(conn.id),
            "message_id": str(res.get("id") or message_id),
            "label_ids": list(res.get("labelIds") or []),
        }

    def mark_read(
        self,
        db: Session,
        message_id: str,
        *,
        read: bool = True,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        if read:
            return self.modify_labels(
                db, message_id, connection_id=connection_id, remove_labels=["UNREAD"]
            )
        return self.modify_labels(
            db, message_id, connection_id=connection_id, add_labels=["UNREAD"]
        )

    def archive_message(
        self,
        db: Session,
        message_id: str,
        *,
        star: bool | None = None,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        add_labels = ["STARRED"] if star is True else []
        remove_labels = ["INBOX"]
        if star is False:
            remove_labels.append("STARRED")
        return self.modify_labels(
            db,
            message_id,
            connection_id=connection_id,
            add_labels=add_labels,
            remove_labels=remove_labels,
        )

    def trash_message(
        self,
        db: Session,
        message_id: str,
        *,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GMAIL,
            connection_id=connection_id,
            any_of_scopes=_GMAIL_MODIFY_SCOPES,
        )
        res = self._client.trash_message(db, conn, token, message_id)
        return {
            "connection_id": str(conn.id),
            "message_id": str(res.get("id") or message_id),
            "trashed": True,
            "label_ids": list(res.get("labelIds") or []),
        }

    def create_draft(
        self,
        db: Session,
        payload: GmailCreateDraftRequest,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GMAIL,
            connection_id=payload.connection_id,
            any_of_scopes=_GMAIL_DRAFT_SCOPES,
        )
        raw_b64 = encode_rfc2822_base64url(
            to=payload.to,
            cc=payload.cc,
            bcc=payload.bcc,
            subject=payload.subject,
            body_text=payload.body_text,
            body_html=payload.body_html,
        )
        res = self._client.create_draft(
            db,
            conn,
            token,
            raw_b64=raw_b64,
            thread_id=payload.thread_id,
        )
        return {
            "connection_id": str(conn.id),
            "draft_id": str(res.get("id") or ""),
            "message_id": str((res.get("message") or {}).get("id") or ""),
            "subject": payload.subject,
            "to": payload.to,
        }

    def send_message(
        self,
        db: Session,
        payload: GmailSendMessageRequest,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GMAIL,
            connection_id=payload.connection_id,
            any_of_scopes=_GMAIL_SEND_SCOPES,
        )
        self._manager.reserve_idempotency_key(
            provider=IntegrationProvider.GMAIL,
            connection_id=conn.id,
            operation="send_message",
            idempotency_key=payload.idempotency_key,
            db=db,
        )
        if payload.thread_id:
            validate_gmail_identifier(payload.thread_id, field_name="thread_id")
        raw_b64 = encode_rfc2822_base64url(
            to=payload.to,
            cc=payload.cc,
            bcc=payload.bcc,
            subject=payload.subject,
            body_text=payload.body_text,
            body_html=payload.body_html,
            in_reply_to=payload.in_reply_to,
        )
        res = self._client.send_message(
            db,
            conn,
            token,
            raw_b64=raw_b64,
            thread_id=payload.thread_id,
        )
        return {
            "connection_id": str(conn.id),
            "sent": True,
            "message_id": str(res.get("id") or ""),
            "thread_id": str(res.get("threadId") or payload.thread_id or ""),
            "to": payload.to,
            "subject": payload.subject,
        }
