"""GitHub service layer enforcing repo validation, untrusted text neutralization, and write idempotency."""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.orchestration.context_builder import neutralize_untrusted_text
from app.core.constants import IntegrationProvider, IntegrationSyncStatus
from app.events.event_types import EventType
from app.integrations.github.client import GitHubClient
from app.integrations.integration_manager import IntegrationManager
from app.integrations.schemas import (
    GitHubCommentRequest,
    GitHubCreateIssueRequest,
    GitHubIssueItem,
    GitHubPullRequestItem,
    GitHubRepositoryItem,
    GitHubUpdateIssueRequest,
)

_GH_READ_SCOPES = ("repo", "public_repo", "read:user")
_GH_WRITE_SCOPES = ("repo", "public_repo")


def _to_repo_item(raw: dict[str, Any]) -> GitHubRepositoryItem:
    return GitHubRepositoryItem(
        id=int(raw.get("id") or 0),
        name=str(raw.get("name") or ""),
        full_name=str(raw.get("full_name") or ""),
        private=bool(raw.get("private", False)),
        description=neutralize_untrusted_text(str(raw.get("description") or ""), max_chars=500),
        default_branch=str(raw.get("default_branch") or "main"),
        html_url=str(raw.get("html_url") or ""),
        open_issues_count=int(raw.get("open_issues_count") or 0),
        stargazers_count=int(raw.get("stargazers_count") or 0),
        updated_at=str(raw.get("updated_at") or "") or None,
    )


def _to_issue_item(raw: dict[str, Any]) -> GitHubIssueItem:
    user = raw.get("user") if isinstance(raw.get("user"), dict) else {}
    labels = [
        neutralize_untrusted_text(str(lbl.get("name") or ""), max_chars=80)
        for lbl in (raw.get("labels") or [])
        if isinstance(lbl, dict) and lbl.get("name")
    ]
    assignees = [
        str(a.get("login") or "")
        for a in (raw.get("assignees") or [])
        if isinstance(a, dict) and a.get("login")
    ]
    return GitHubIssueItem(
        number=int(raw.get("number") or 0),
        title=neutralize_untrusted_text(str(raw.get("title") or ""), max_chars=400),
        state=str(raw.get("state") or "open"),
        body=neutralize_untrusted_text(str(raw.get("body") or ""), max_chars=8000),
        author=neutralize_untrusted_text(str(user.get("login") or ""), max_chars=120),
        labels=labels,
        assignees=assignees,
        html_url=str(raw.get("html_url") or ""),
        created_at=str(raw.get("created_at") or "") or None,
        updated_at=str(raw.get("updated_at") or "") or None,
    )


def _to_pr_item(raw: dict[str, Any], files: list[dict[str, Any]] | None = None) -> GitHubPullRequestItem:
    user = raw.get("user") if isinstance(raw.get("user"), dict) else {}
    head = raw.get("head") if isinstance(raw.get("head"), dict) else {}
    base = raw.get("base") if isinstance(raw.get("base"), dict) else {}
    safe_files: list[dict[str, Any]] = []
    if files:
        for item in files[:50]:
            safe_files.append(
                {
                    "filename": neutralize_untrusted_text(str(item.get("filename") or ""), max_chars=300),
                    "status": str(item.get("status") or ""),
                    "additions": int(item.get("additions") or 0),
                    "deletions": int(item.get("deletions") or 0),
                    "changes": int(item.get("changes") or 0),
                }
            )
    return GitHubPullRequestItem(
        number=int(raw.get("number") or 0),
        title=neutralize_untrusted_text(str(raw.get("title") or ""), max_chars=400),
        state=str(raw.get("state") or "open"),
        body=neutralize_untrusted_text(str(raw.get("body") or ""), max_chars=8000),
        author=neutralize_untrusted_text(str(user.get("login") or ""), max_chars=120),
        draft=bool(raw.get("draft", False)),
        head_ref=str(head.get("ref") or ""),
        base_ref=str(base.get("ref") or ""),
        mergeable_state=str(raw.get("mergeable_state") or "") or None,
        changed_files_count=(
            int(raw["changed_files"])
            if raw.get("changed_files") is not None
            else (len(files) if files is not None else None)
        ),
        changed_files=safe_files,
        html_url=str(raw.get("html_url") or ""),
    )


class GitHubService:
    """GitHub domain operations with ownership validation, sanitization, and rate-limit safety."""

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager
        self._client = GitHubClient(manager)

    def list_repositories(
        self,
        db: Session,
        *,
        connection_id: UUID | None = None,
        query: str | None = None,
        per_page: int = 20,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_READ_SCOPES,
        )
        self._manager.events.emit(
            EventType.INTEGRATION_SYNC_STARTED,
            {
                "provider": "github",
                "connection_id": str(conn.id),
                "resource_type": "repositories",
            },
        )
        try:
            raw = self._client.list_repositories(db, conn, token, query=query, per_page=per_page)
            repos = [_to_repo_item(item).model_dump(mode="json") for item in raw]
            self._manager.record_sync_state(
                db,
                conn,
                resource_type="repositories",
                status=IntegrationSyncStatus.COMPLETED,
                cursor=query or "user/repos",
            )
            self._manager.events.emit(
                EventType.INTEGRATION_SYNC_COMPLETED,
                {
                    "provider": "github",
                    "connection_id": str(conn.id),
                    "resource_type": "repositories",
                    "count": len(repos),
                },
            )
            return {
                "connection_id": str(conn.id),
                "account": conn.account_identifier,
                "repositories": repos,
                "total": len(repos),
                "untrusted_source": True,
            }
        except Exception as exc:
            self._manager.record_sync_state(
                db,
                conn,
                resource_type="repositories",
                status=IntegrationSyncStatus.FAILED,
                error=str(exc),
            )
            self._manager.events.emit(
                EventType.INTEGRATION_SYNC_FAILED,
                {"provider": "github", "connection_id": str(conn.id), "resource_type": "repositories"},
            )
            raise

    def get_repository(
        self,
        db: Session,
        repository: str,
        *,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_READ_SCOPES,
        )
        raw = self._client.get_repository(db, conn, token, repository)
        return {
            "connection_id": str(conn.id),
            "account": conn.account_identifier,
            "repository": _to_repo_item(raw).model_dump(mode="json"),
        }

    def list_branches(
        self,
        db: Session,
        repository: str,
        *,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_READ_SCOPES,
        )
        raw = self._client.list_branches(db, conn, token, repository)
        branches = [
            {
                "name": str(b.get("name") or ""),
                "protected": bool(b.get("protected", False)),
                "sha": str(((b.get("commit") or {}).get("sha")) or "")[:16],
            }
            for b in raw
        ]
        return {"connection_id": str(conn.id), "repository": repository, "branches": branches}

    def list_commits(
        self,
        db: Session,
        repository: str,
        *,
        sha: str | None = None,
        per_page: int = 15,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_READ_SCOPES,
        )
        raw = self._client.list_commits(db, conn, token, repository, sha=sha, per_page=per_page)
        commits = []
        for item in raw:
            commit_obj = item.get("commit") if isinstance(item.get("commit"), dict) else {}
            author_obj = commit_obj.get("author") if isinstance(commit_obj.get("author"), dict) else {}
            commits.append(
                {
                    "sha": str(item.get("sha") or "")[:16],
                    "message": neutralize_untrusted_text(
                        str(commit_obj.get("message") or ""), max_chars=500
                    ),
                    "author": neutralize_untrusted_text(
                        str(author_obj.get("name") or ""), max_chars=120
                    ),
                    "date": str(author_obj.get("date") or "") or None,
                    "untrusted_source": True,
                }
            )
        return {
            "connection_id": str(conn.id),
            "repository": repository,
            "commits": commits,
            "untrusted_source": True,
        }

    def list_issues(
        self,
        db: Session,
        repository: str,
        *,
        state: str = "open",
        per_page: int = 25,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_READ_SCOPES,
        )
        raw = self._client.list_issues(db, conn, token, repository, state=state, per_page=per_page)
        issues = [_to_issue_item(item).model_dump(mode="json") for item in raw]
        return {
            "connection_id": str(conn.id),
            "account": conn.account_identifier,
            "repository": repository,
            "issues": issues,
            "total": len(issues),
            "untrusted_source": True,
        }

    def get_issue(
        self,
        db: Session,
        repository: str,
        issue_number: int,
        *,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_READ_SCOPES,
        )
        raw = self._client.get_issue(db, conn, token, repository, issue_number)
        return {
            "connection_id": str(conn.id),
            "repository": repository,
            "issue": _to_issue_item(raw).model_dump(mode="json"),
        }

    def create_issue(
        self,
        db: Session,
        payload: GitHubCreateIssueRequest,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=payload.connection_id,
            any_of_scopes=_GH_WRITE_SCOPES,
        )
        self._manager.reserve_idempotency_key(
            provider=IntegrationProvider.GITHUB,
            connection_id=conn.id,
            operation="create_issue",
            idempotency_key=payload.idempotency_key,
            db=db,
        )
        body: dict[str, Any] = {"title": payload.title.strip()}
        if payload.body is not None:
            body["body"] = payload.body
        if payload.labels:
            body["labels"] = list(payload.labels)
        if payload.assignees:
            body["assignees"] = list(payload.assignees)
        created = self._client.create_issue(db, conn, token, payload.repository, body)
        return {
            "connection_id": str(conn.id),
            "repository": payload.repository,
            "created": True,
            "issue": _to_issue_item(created).model_dump(mode="json"),
        }

    def update_issue(
        self,
        db: Session,
        issue_number: int,
        payload: GitHubUpdateIssueRequest,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=payload.connection_id,
            any_of_scopes=_GH_WRITE_SCOPES,
        )
        body: dict[str, Any] = {}
        if payload.title is not None:
            body["title"] = payload.title.strip()
        if payload.body is not None:
            body["body"] = payload.body
        if payload.state is not None:
            body["state"] = payload.state
        if payload.labels is not None:
            body["labels"] = list(payload.labels)
        if payload.assignees is not None:
            body["assignees"] = list(payload.assignees)
        updated = self._client.update_issue(db, conn, token, payload.repository, issue_number, body)
        return {
            "connection_id": str(conn.id),
            "repository": payload.repository,
            "updated": True,
            "issue": _to_issue_item(updated).model_dump(mode="json"),
        }

    def add_issue_comment(
        self,
        db: Session,
        issue_number: int,
        payload: GitHubCommentRequest,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=payload.connection_id,
            any_of_scopes=_GH_WRITE_SCOPES,
        )
        self._manager.reserve_idempotency_key(
            provider=IntegrationProvider.GITHUB,
            connection_id=conn.id,
            operation="add_issue_comment",
            idempotency_key=payload.idempotency_key,
            db=db,
        )
        created = self._client.add_issue_comment(
            db, conn, token, payload.repository, issue_number, payload.body
        )
        return {
            "connection_id": str(conn.id),
            "repository": payload.repository,
            "issue_number": issue_number,
            "comment_id": created.get("id"),
            "html_url": created.get("html_url"),
        }

    def list_pull_requests(
        self,
        db: Session,
        repository: str,
        *,
        state: str = "open",
        per_page: int = 25,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_READ_SCOPES,
        )
        raw = self._client.list_pull_requests(
            db, conn, token, repository, state=state, per_page=per_page
        )
        prs = [_to_pr_item(item).model_dump(mode="json") for item in raw]
        return {
            "connection_id": str(conn.id),
            "account": conn.account_identifier,
            "repository": repository,
            "pull_requests": prs,
            "total": len(prs),
            "untrusted_source": True,
        }

    def get_pull_request(
        self,
        db: Session,
        repository: str,
        pr_number: int,
        *,
        include_files: bool = True,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_READ_SCOPES,
        )
        raw = self._client.get_pull_request(db, conn, token, repository, pr_number)
        files = (
            self._client.list_pull_request_files(db, conn, token, repository, pr_number)
            if include_files
            else None
        )
        return {
            "connection_id": str(conn.id),
            "repository": repository,
            "pull_request": _to_pr_item(raw, files).model_dump(mode="json"),
        }

    def create_pr_review(
        self,
        db: Session,
        repository: str,
        pr_number: int,
        *,
        body: str,
        event: str = "COMMENT",
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_WRITE_SCOPES,
        )
        created = self._client.create_pr_review(
            db, conn, token, repository, pr_number, body=body, event=event
        )
        return {
            "connection_id": str(conn.id),
            "repository": repository,
            "pr_number": pr_number,
            "review_id": created.get("id"),
            "state": created.get("state"),
        }

    def merge_pull_request(
        self,
        db: Session,
        repository: str,
        pr_number: int,
        *,
        merge_method: str = "merge",
        commit_title: str | None = None,
        idempotency_key: str | None = None,
        connection_id: UUID | None = None,
    ) -> dict[str, Any]:
        conn, token = self._manager.resolve_connection(
            db,
            provider=IntegrationProvider.GITHUB,
            connection_id=connection_id,
            any_of_scopes=_GH_WRITE_SCOPES,
        )
        self._manager.reserve_idempotency_key(
            provider=IntegrationProvider.GITHUB,
            connection_id=conn.id,
            operation=f"merge_pr:{repository}:{pr_number}",
            idempotency_key=idempotency_key,
            db=db,
        )
        res = self._client.merge_pull_request(
            db,
            conn,
            token,
            repository,
            pr_number,
            merge_method=merge_method,
            commit_title=commit_title,
        )
        return {
            "connection_id": str(conn.id),
            "repository": repository,
            "pr_number": pr_number,
            "merged": bool(res.get("merged", True)),
            "sha": res.get("sha"),
            "message": res.get("message"),
        }
