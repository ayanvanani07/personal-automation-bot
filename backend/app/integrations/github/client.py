"""Official GitHub REST API client routed through IntegrationManager (repo delete omitted)."""

from typing import Any

from sqlalchemy.orm import Session

from app.core.constants import IntegrationProvider
from app.integrations.github.schemas import parse_repository_slug
from app.integrations.integration_config import GITHUB_API_BASE_URL
from app.integrations.integration_manager import IntegrationManager
from app.models.integration import IntegrationConnection

_GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


class GitHubClient:
    """Official GitHub REST v3 HTTP wrapper respecting rate limits and repository safety boundaries."""

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager

    def get_user(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
    ) -> tuple[dict[str, Any], int | None]:
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path="/user",
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        rem_raw = resp.headers.get("X-RateLimit-Remaining")
        rem = int(rem_raw) if rem_raw and rem_raw.isdigit() else None
        return dict(resp.json()), rem

    def list_repositories(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        *,
        query: str | None = None,
        per_page: int = 20,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(100, int(per_page)))
        if query and query.strip():
            resp = self._manager.request_api(
                db,
                provider=IntegrationProvider.GITHUB,
                connection=connection,
                access_token=token,
                transport_key="github",
                base_url=GITHUB_API_BASE_URL,
                method="GET",
                path="/search/repositories",
                params={"q": query.strip(), "per_page": limit},
                extra_headers=_GITHUB_HEADERS,
                idempotent=True,
            )
            return list((resp.json() or {}).get("items") or [])

        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path="/user/repos",
            params={"sort": "updated", "per_page": limit, "affiliation": "owner,collaborator"},
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        payload = resp.json()
        return list(payload) if isinstance(payload, list) else []

    def get_repository(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
    ) -> dict[str, Any]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path=f"/repos/{owner}/{repo}",
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        return dict(resp.json())

    def list_branches(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        *,
        per_page: int = 30,
    ) -> list[dict[str, Any]]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path=f"/repos/{owner}/{repo}/branches",
            params={"per_page": max(1, min(100, int(per_page)))},
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        payload = resp.json()
        return list(payload) if isinstance(payload, list) else []

    def list_commits(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        *,
        sha: str | None = None,
        per_page: int = 20,
    ) -> list[dict[str, Any]]:
        owner, repo = parse_repository_slug(repository)
        params: dict[str, Any] = {"per_page": max(1, min(100, int(per_page)))}
        if sha and sha.strip():
            params["sha"] = sha.strip()
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path=f"/repos/{owner}/{repo}/commits",
            params=params,
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        payload = resp.json()
        return list(payload) if isinstance(payload, list) else []

    def list_issues(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        *,
        state: str = "open",
        per_page: int = 25,
    ) -> list[dict[str, Any]]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path=f"/repos/{owner}/{repo}/issues",
            params={"state": state, "per_page": max(1, min(100, int(per_page)))},
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        payload = resp.json()
        return [
            item
            for item in (payload if isinstance(payload, list) else [])
            if isinstance(item, dict) and "pull_request" not in item
        ]

    def get_issue(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        issue_number: int,
    ) -> dict[str, Any]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path=f"/repos/{owner}/{repo}/issues/{int(issue_number)}",
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        return dict(resp.json())

    def create_issue(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="POST",
            path=f"/repos/{owner}/{repo}/issues",
            json_body=body,
            extra_headers=_GITHUB_HEADERS,
            idempotent=False,
        )
        return dict(resp.json())

    def update_issue(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        issue_number: int,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="PATCH",
            path=f"/repos/{owner}/{repo}/issues/{int(issue_number)}",
            json_body=body,
            extra_headers=_GITHUB_HEADERS,
            idempotent=False,
        )
        return dict(resp.json())

    def add_issue_comment(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        issue_number: int,
        body: str,
    ) -> dict[str, Any]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="POST",
            path=f"/repos/{owner}/{repo}/issues/{int(issue_number)}/comments",
            json_body={"body": body},
            extra_headers=_GITHUB_HEADERS,
            idempotent=False,
        )
        return dict(resp.json())

    def list_pull_requests(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        *,
        state: str = "open",
        per_page: int = 25,
    ) -> list[dict[str, Any]]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path=f"/repos/{owner}/{repo}/pulls",
            params={"state": state, "per_page": max(1, min(100, int(per_page)))},
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        payload = resp.json()
        return list(payload) if isinstance(payload, list) else []

    def get_pull_request(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        pr_number: int,
    ) -> dict[str, Any]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path=f"/repos/{owner}/{repo}/pulls/{int(pr_number)}",
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        return dict(resp.json())

    def list_pull_request_files(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        pr_number: int,
    ) -> list[dict[str, Any]]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="GET",
            path=f"/repos/{owner}/{repo}/pulls/{int(pr_number)}/files",
            params={"per_page": 50},
            extra_headers=_GITHUB_HEADERS,
            idempotent=True,
        )
        payload = resp.json()
        return list(payload) if isinstance(payload, list) else []

    def create_pr_review(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        pr_number: int,
        *,
        body: str,
        event: str = "COMMENT",
    ) -> dict[str, Any]:
        owner, repo = parse_repository_slug(repository)
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="POST",
            path=f"/repos/{owner}/{repo}/pulls/{int(pr_number)}/reviews",
            json_body={"body": body, "event": event},
            extra_headers=_GITHUB_HEADERS,
            idempotent=False,
        )
        return dict(resp.json())

    def merge_pull_request(
        self,
        db: Session,
        connection: IntegrationConnection,
        token: str,
        repository: str,
        pr_number: int,
        *,
        merge_method: str = "merge",
        commit_title: str | None = None,
    ) -> dict[str, Any]:
        owner, repo = parse_repository_slug(repository)
        body: dict[str, Any] = {"merge_method": merge_method}
        if commit_title:
            body["commit_title"] = commit_title
        resp = self._manager.request_api(
            db,
            provider=IntegrationProvider.GITHUB,
            connection=connection,
            access_token=token,
            transport_key="github",
            base_url=GITHUB_API_BASE_URL,
            method="PUT",
            path=f"/repos/{owner}/{repo}/pulls/{int(pr_number)}/merge",
            json_body=body,
            extra_headers=_GITHUB_HEADERS,
            idempotent=False,
        )
        return dict(resp.json())
