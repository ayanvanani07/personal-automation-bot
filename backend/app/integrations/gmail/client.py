"""Official Gmail REST API v1 client with MIME encoding and safe payload decoding."""

import base64
from email.message import EmailMessage
from typing import Any

from sqlalchemy.orm import Session

from app.core.constants import IntegrationProvider
from app.integrations.gmail.schemas import (
    sanitize_email_header_value,
    validate_gmail_identifier,
)
from app.integrations.integration_config import GMAIL_API_BASE_URL
from app.integrations.integration_manager import IntegrationManager
from app.models.integration import IntegrationConnection


def encode_rfc2822_base64url(
    *,
    to: list[str],
    subject: str,
    body_text: str,
    body_html: str | None = None,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    in_reply_to: str | None = None,
) -> str:
    """Construct a strict CRLF-safe RFC 2822 email payload encoded as Gmail base64url."""
    msg = EmailMessage()
    msg["To"] = ", ".join(sanitize_email_header_value(addr, field_name="to") for addr in to)
    if cc:
        msg["Cc"] = ", ".join(sanitize_email_header_value(addr, field_name="cc") for addr in cc)
    if bcc:
        msg["Bcc"] = ", ".join(sanitize_email_header_value(addr, field_name="bcc") for addr in bcc)
    msg["Subject"] = sanitize_email_header_value(subject, field_name="subject")
    if in_reply_to and in_reply_to.strip():
        clean_reply = sanitize_email_header_value(in_reply_to, field_name="in_reply_to")
        msg["In-Reply-To"] = clean_reply
        msg["References"] = clean_reply

    msg.set_content(body_text)
    if body_html:
        msg.add_alternative(body_html, subtype="html")

    raw_bytes = msg.as_bytes()
    return base64.urlsafe_b64encode(raw_bytes).decode("ascii").rstrip("=")


def decode_base64url_utf8(raw_data: str | None) -> str:
    if not raw_data:
        return ""
    padded = raw_data + "=" * ((4 - len(raw_data) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""


class GmailClient:
    """Official Gmail v1 HTTP API wrapper routed through IntegrationManager."""

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager

    def get_profile(self, db: Session, connection: IntegrationConnection, token: str) -> dict[str, Any]:
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="GET",
            path="/users/me/profile",
            idempotent=True,
        )
        return dict(resp.json())

    def list_messages(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        *,
        query: str | None = None,
        label_ids: list[str] | None = None,
        max_results: int = 20,
        page_token: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"maxResults": max(1, min(100, int(max_results)))}
        if query and query.strip():
            params["q"] = query.strip()
        if label_ids:
            params["labelIds"] = [lbl.strip() for lbl in label_ids if lbl.strip()]
        if page_token and page_token.strip():
            params["pageToken"] = page_token.strip()
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="GET",
            path="/users/me/messages",
            params=params,
            idempotent=True,
        )
        return dict(resp.json())

    def get_message(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        message_id: str,
        *,
        fmt: str = "full",
    ) -> dict[str, Any]:
        msg_id = validate_gmail_identifier(message_id, field_name="message_id")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="GET",
            path=f"/users/me/messages/{msg_id}",
            params={"format": fmt},
            idempotent=True,
        )
        return dict(resp.json())

    def get_thread(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        thread_id: str,
    ) -> dict[str, Any]:
        tid = validate_gmail_identifier(thread_id, field_name="thread_id")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="GET",
            path=f"/users/me/threads/{tid}",
            params={"format": "full"},
            idempotent=True,
        )
        return dict(resp.json())

    def list_labels(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
    ) -> list[dict[str, Any]]:
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="GET",
            path="/users/me/labels",
            idempotent=True,
        )
        data = resp.json()
        return list(data.get("labels") or [])

    def modify_message(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        message_id: str,
        *,
        add_label_ids: list[str] | None = None,
        remove_label_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        msg_id = validate_gmail_identifier(message_id, field_name="message_id")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="POST",
            path=f"/users/me/messages/{msg_id}/modify",
            json_body={
                "addLabelIds": list(add_label_ids or []),
                "removeLabelIds": list(remove_label_ids or []),
            },
            idempotent=False,
        )
        return dict(resp.json())

    def trash_message(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        message_id: str,
    ) -> dict[str, Any]:
        msg_id = validate_gmail_identifier(message_id, field_name="message_id")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="POST",
            path=f"/users/me/messages/{msg_id}/trash",
            json_body={},
            idempotent=False,
        )
        return dict(resp.json())

    def create_draft(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        *,
        raw_b64: str,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        msg_obj: dict[str, Any] = {"raw": raw_b64}
        if thread_id:
            msg_obj["threadId"] = validate_gmail_identifier(thread_id, field_name="thread_id")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="POST",
            path="/users/me/drafts",
            json_body={"message": msg_obj},
            idempotent=False,
        )
        return dict(resp.json())

    def send_message(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        *,
        raw_b64: str,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"raw": raw_b64}
        if thread_id:
            body["threadId"] = validate_gmail_identifier(thread_id, field_name="thread_id")
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GMAIL,
            connection=connection,
            access_token=token,
            transport_key="gmail",
            base_url=GMAIL_API_BASE_URL,
            method="POST",
            path="/users/me/messages/send",
            json_body=body,
            idempotent=False,
        )
        return dict(resp.json())
