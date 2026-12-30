"""GitHub IntegrationAdapter and 13 registered ToolInterface implementations."""

import time
from typing import Any
from uuid import UUID

from app.core.constants import (
    IntegrationConnectionStatus,
    IntegrationProvider,
    RiskLevel,
    ToolCategory,
)
from app.core.exceptions import DomainValidationError
from app.database.session import session_scope
from app.integrations.base.integration_interface import IntegrationAdapter
from app.integrations.exceptions import IntegrationError
from app.integrations.github.client import GitHubClient
from app.integrations.github.schemas import parse_repository_slug
from app.integrations.github.service import GitHubService
from app.integrations.integration_config import PROVIDER_SPECS
from app.integrations.integration_manager import IntegrationManager
from app.integrations.schemas import (
    GitHubCommentRequest,
    GitHubCreateIssueRequest,
    GitHubUpdateIssueRequest,
    IntegrationHealthResponse,
)
from app.models.integration import IntegrationConnection
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.utils.datetime_utils import utc_now


def _opt_uuid(raw: Any) -> UUID | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        return raw if isinstance(raw, UUID) else UUID(str(raw).strip())
    except ValueError as exc:
        raise DomainValidationError("'connection_id' must be a valid UUID.") from exc


def _req_str(raw: Any, field: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise DomainValidationError(f"'{field}' must be a non-empty string.")
    return raw.strip()


def _req_repo(raw: Any) -> str:
    slug = _req_str(raw, "repository")
    try:
        owner, repo = parse_repository_slug(slug)
        return f"{owner}/{repo}"
    except IntegrationError as exc:
        raise DomainValidationError(exc.message) from exc


def _req_positive_int(raw: Any, field: str) -> int:
    try:
        val = int(raw)
    except (TypeError, ValueError) as exc:
        raise DomainValidationError(f"'{field}' must be a positive integer.") from exc
    if val <= 0:
        raise DomainValidationError(f"'{field}' must be a positive integer.")
    return val


class _GitHubToolBase(ToolInterface):
    def __init__(self, service: GitHubService) -> None:
        self._service = service

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return round((time.perf_counter() - started) * 1000.0, 2)

    @staticmethod
    def _error_result(tool_name: str, started: float, exc: IntegrationError) -> ToolResult:
        return ToolResult(
            success=False,
            tool_name=tool_name,
            message=exc.message,
            error=exc.error_code,
            duration_ms=_GitHubToolBase._elapsed_ms(started),
        )


class GitHubListRepositoriesTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_list_repositories",
        description="List authenticated GitHub repositories or search public repositories.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "query": {"type": "string"},
                "per_page": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "query": str(parameters["query"]).strip() if parameters.get("query") else None,
            "per_page": max(1, min(50, int(parameters.get("per_page", 20)))),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:{parameters.get('connection_id') or 'default'}:repos"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_repositories(
                    db,
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                    query=parameters.get("query"),
                    per_page=int(parameters.get("per_page", 20)),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {data['total']} GitHub repository record(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubGetRepositoryTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_get_repository",
        description="Retrieve metadata for a GitHub repository ('owner/repo').",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["repository"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:repo:{parameters.get('repository', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.get_repository(
                    db,
                    parameters["repository"],
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Retrieved GitHub repository details.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubListBranchesTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_list_branches",
        description="List branches in a GitHub repository ('owner/repo').",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["repository"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:branches:{parameters.get('repository', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_branches(
                    db,
                    parameters["repository"],
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {len(data['branches'])} branch(es).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubListCommitsTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_list_commits",
        description="Retrieve recent commits for a GitHub repository ('owner/repo').",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["repository"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "sha": {"type": "string"},
                "per_page": {"type": "integer", "minimum": 1, "maximum": 50, "default": 15},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
            "sha": str(parameters["sha"]).strip() if parameters.get("sha") else None,
            "per_page": max(1, min(50, int(parameters.get("per_page", 15)))),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:commits:{parameters.get('repository', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_commits(
                    db,
                    parameters["repository"],
                    sha=parameters.get("sha"),
                    per_page=int(parameters.get("per_page", 15)),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Retrieved {len(data['commits'])} recent commit(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubListIssuesTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_list_issues",
        description="List issues in a GitHub repository ('owner/repo').",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["repository"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "state": {"type": "string", "enum": ["open", "closed", "all"], "default": "open"},
                "per_page": {"type": "integer", "minimum": 1, "maximum": 50, "default": 25},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        state = str(parameters.get("state") or "open").strip().lower()
        if state not in {"open", "closed", "all"}:
            raise DomainValidationError("'state' must be 'open', 'closed', or 'all'.")
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
            "state": state,
            "per_page": max(1, min(50, int(parameters.get("per_page", 25)))),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:issues:{parameters.get('repository', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_issues(
                    db,
                    parameters["repository"],
                    state=parameters.get("state", "open"),
                    per_page=int(parameters.get("per_page", 25)),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {data['total']} GitHub issue(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubGetIssueTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_get_issue",
        description="Get sanitized details for a single GitHub issue.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["repository", "issue_number"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "issue_number": {"type": "integer", "minimum": 1},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
            "issue_number": _req_positive_int(parameters.get("issue_number"), "issue_number"),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:issue:{parameters.get('repository', '')}#{parameters.get('issue_number', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.get_issue(
                    db,
                    parameters["repository"],
                    int(parameters["issue_number"]),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Retrieved GitHub issue details.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubCreateIssueTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_create_issue",
        description="Create a GitHub issue in 'owner/repo' (requires explicit approval/confirmation).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["repository", "title"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "title": {"type": "string"},
                "body": {"type": "string"},
                "labels": {"type": "array", "items": {"type": "string"}},
                "assignees": {"type": "array", "items": {"type": "string"}},
                "idempotency_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        req = GitHubCreateIssueRequest(
            connection_id=cid,
            repository=_req_repo(parameters.get("repository")),
            title=_req_str(parameters.get("title"), "title"),
            body=parameters.get("body"),
            labels=list(parameters.get("labels") or []),
            assignees=list(parameters.get("assignees") or []),
            idempotency_key=parameters.get("idempotency_key"),
        )
        return req.model_dump(mode="json", exclude={"approval_id"})

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:create_issue:{parameters.get('repository', '')}"

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            req = GitHubCreateIssueRequest.model_validate(parameters)
            if not req.idempotency_key and context.task_step_id is not None:
                req.idempotency_key = f"step:{context.task_step_id}"
            with session_scope() as db:
                data = self._service.create_issue(db, req)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Created GitHub issue.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubUpdateIssueTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_update_issue",
        description="Update a GitHub issue in 'owner/repo' (requires explicit confirmation).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["repository", "issue_number"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "issue_number": {"type": "integer", "minimum": 1},
                "title": {"type": "string"},
                "body": {"type": "string"},
                "state": {"type": "string", "enum": ["open", "closed"]},
                "labels": {"type": "array", "items": {"type": "string"}},
                "assignees": {"type": "array", "items": {"type": "string"}},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        issue_num = _req_positive_int(parameters.get("issue_number"), "issue_number")
        req = GitHubUpdateIssueRequest(
            connection_id=cid,
            repository=_req_repo(parameters.get("repository")),
            title=parameters.get("title"),
            body=parameters.get("body"),
            state=parameters.get("state"),
            labels=parameters.get("labels"),
            assignees=parameters.get("assignees"),
        )
        dumped = req.model_dump(mode="json", exclude={"approval_id"})
        dumped["issue_number"] = issue_num
        return dumped

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:update_issue:{parameters.get('repository', '')}#{parameters.get('issue_number', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            issue_num = _req_positive_int(parameters.get("issue_number"), "issue_number")
            req_data = {k: v for k, v in parameters.items() if k != "issue_number"}
            req = GitHubUpdateIssueRequest.model_validate(req_data)
            with session_scope() as db:
                data = self._service.update_issue(db, issue_num, req)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Updated GitHub issue.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubAddIssueCommentTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_add_issue_comment",
        description="Post a comment on a GitHub issue or pull request (requires explicit confirmation).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["repository", "issue_number", "body"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "issue_number": {"type": "integer", "minimum": 1},
                "body": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        issue_num = _req_positive_int(parameters.get("issue_number"), "issue_number")
        req = GitHubCommentRequest(
            connection_id=cid,
            repository=_req_repo(parameters.get("repository")),
            body=_req_str(parameters.get("body"), "body"),
            idempotency_key=parameters.get("idempotency_key"),
        )
        dumped = req.model_dump(mode="json", exclude={"approval_id"})
        dumped["issue_number"] = issue_num
        return dumped

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:comment:{parameters.get('repository', '')}#{parameters.get('issue_number', '')}"

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            issue_num = _req_positive_int(parameters.get("issue_number"), "issue_number")
            req_data = {k: v for k, v in parameters.items() if k != "issue_number"}
            req = GitHubCommentRequest.model_validate(req_data)
            if not req.idempotency_key and context.task_step_id is not None:
                req.idempotency_key = f"step:{context.task_step_id}"
            with session_scope() as db:
                data = self._service.add_issue_comment(db, issue_num, req)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Posted GitHub issue comment.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubListPullRequestsTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_list_pull_requests",
        description="List pull requests in a GitHub repository ('owner/repo').",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["repository"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "state": {"type": "string", "enum": ["open", "closed", "all"], "default": "open"},
                "per_page": {"type": "integer", "minimum": 1, "maximum": 50, "default": 25},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        state = str(parameters.get("state") or "open").strip().lower()
        if state not in {"open", "closed", "all"}:
            raise DomainValidationError("'state' must be 'open', 'closed', or 'all'.")
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
            "state": state,
            "per_page": max(1, min(50, int(parameters.get("per_page", 25)))),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:pulls:{parameters.get('repository', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.list_pull_requests(
                    db,
                    parameters["repository"],
                    state=parameters.get("state", "open"),
                    per_page=int(parameters.get("per_page", 25)),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {data['total']} GitHub pull request(s).",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubGetPullRequestTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_get_pull_request",
        description="Get pull request metadata and changed files list for a GitHub PR.",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["repository", "pr_number"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "pr_number": {"type": "integer", "minimum": 1},
                "include_files": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
            "pr_number": _req_positive_int(parameters.get("pr_number"), "pr_number"),
            "include_files": bool(parameters.get("include_files", True)),
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:pull:{parameters.get('repository', '')}#{parameters.get('pr_number', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.get_pull_request(
                    db,
                    parameters["repository"],
                    int(parameters["pr_number"]),
                    include_files=bool(parameters.get("include_files", True)),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Retrieved GitHub pull request details.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubCreatePRReviewTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_create_pr_review",
        description="Submit a pull request review comment (requires explicit confirmation).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["repository", "pr_number", "body"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "pr_number": {"type": "integer", "minimum": 1},
                "body": {"type": "string"},
                "event": {"type": "string", "enum": ["COMMENT", "APPROVE", "REQUEST_CHANGES"], "default": "COMMENT"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        event = str(parameters.get("event") or "COMMENT").strip().upper()
        if event not in {"COMMENT", "APPROVE", "REQUEST_CHANGES"}:
            raise DomainValidationError("'event' must be COMMENT, APPROVE, or REQUEST_CHANGES.")
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
            "pr_number": _req_positive_int(parameters.get("pr_number"), "pr_number"),
            "body": _req_str(parameters.get("body"), "body"),
            "event": event,
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:review:{parameters.get('repository', '')}#{parameters.get('pr_number', '')}"

    def execute(self, parameters: dict[str, Any], _context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            with session_scope() as db:
                data = self._service.create_pr_review(
                    db,
                    parameters["repository"],
                    int(parameters["pr_number"]),
                    body=parameters["body"],
                    event=parameters.get("event", "COMMENT"),
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Submitted GitHub pull request review.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubMergePullRequestTool(_GitHubToolBase):
    definition = ToolDefinition(
        name="github_merge_pull_request",
        description="Merge a GitHub pull request (CRITICAL risk requiring explicit high-risk approval).",
        category=ToolCategory.INTEGRATION,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=True,
        parameters_schema={
            "type": "object",
            "required": ["repository", "pr_number"],
            "properties": {
                "connection_id": {"type": "string"},
                "repository": {"type": "string"},
                "pr_number": {"type": "integer", "minimum": 1},
                "merge_method": {"type": "string", "enum": ["merge", "squash", "rebase"], "default": "merge"},
                "commit_title": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        cid = _opt_uuid(parameters.get("connection_id"))
        method = str(parameters.get("merge_method") or "merge").strip().lower()
        if method not in {"merge", "squash", "rebase"}:
            raise DomainValidationError("'merge_method' must be merge, squash, or rebase.")
        return {
            "connection_id": str(cid) if cid else None,
            "repository": _req_repo(parameters.get("repository")),
            "pr_number": _req_positive_int(parameters.get("pr_number"), "pr_number"),
            "merge_method": method,
            "commit_title": str(parameters["commit_title"]).strip()
            if parameters.get("commit_title")
            else None,
            "idempotency_key": str(parameters["idempotency_key"]).strip()
            if parameters.get("idempotency_key")
            else None,
        }

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return f"github:merge:{parameters.get('repository', '')}#{parameters.get('pr_number', '')}"

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        try:
            idem = parameters.get("idempotency_key") or (
                f"step:{context.task_step_id}" if context.task_step_id is not None else None
            )
            with session_scope() as db:
                data = self._service.merge_pull_request(
                    db,
                    parameters["repository"],
                    int(parameters["pr_number"]),
                    merge_method=parameters.get("merge_method", "merge"),
                    commit_title=parameters.get("commit_title"),
                    idempotency_key=idem,
                    connection_id=_opt_uuid(parameters.get("connection_id")),
                )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message="Merged GitHub pull request.",
                data=data,
                duration_ms=self._elapsed_ms(started),
            )
        except IntegrationError as exc:
            return self._error_result(self.definition.name, started, exc)


class GitHubIntegrationAdapter(IntegrationAdapter):
    """Official GitHub REST integration adapter."""

    provider = IntegrationProvider.GITHUB
    display_name = PROVIDER_SPECS[IntegrationProvider.GITHUB].display_name
    description = PROVIDER_SPECS[IntegrationProvider.GITHUB].description
    default_scopes = PROVIDER_SPECS[IntegrationProvider.GITHUB].default_scopes
    allowed_scopes = PROVIDER_SPECS[IntegrationProvider.GITHUB].allowed_scopes

    def __init__(self, manager: IntegrationManager) -> None:
        self._manager = manager
        self._client = GitHubClient(manager)

    def check_health(
        self,
        connection: IntegrationConnection,
        access_token: str,
    ) -> IntegrationHealthResponse:
        with session_scope() as db:
            user, rem = self._client.get_user(db, connection, access_token)
        login = str(user.get("login") or connection.account_identifier)
        return IntegrationHealthResponse(
            provider=self.provider,
            connection_id=connection.id,
            healthy=True,
            status=IntegrationConnectionStatus.CONNECTED,
            checked_at=utc_now(),
            message=f"GitHub API healthy for @{login}.",
            rate_limit_remaining=rem,
        )

    def build_tools(self, manager: IntegrationManager) -> list[ToolInterface]:
        svc = GitHubService(manager)
        return [
            GitHubListRepositoriesTool(svc),
            GitHubGetRepositoryTool(svc),
            GitHubListBranchesTool(svc),
            GitHubListCommitsTool(svc),
            GitHubListIssuesTool(svc),
            GitHubGetIssueTool(svc),
            GitHubCreateIssueTool(svc),
            GitHubUpdateIssueTool(svc),
            GitHubAddIssueCommentTool(svc),
            GitHubListPullRequestsTool(svc),
            GitHubGetPullRequestTool(svc),
            GitHubCreatePRReviewTool(svc),
            GitHubMergePullRequestTool(svc),
        ]
