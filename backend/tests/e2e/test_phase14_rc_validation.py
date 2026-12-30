"""Phase 14 Release Candidate real-world validation tests across workflows, upgrades, and failures."""

from __future__ import annotations

import asyncio
import functools
import io
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.util import CommandError
from fastapi.testclient import TestClient

from app.ai.orchestration.plan_validator import PlanValidator
from app.ai.orchestration.schemas import AIPlanProposal, PlanStepProposal
from app.automation.engine import AutomationEngine
from app.core.config import Settings
from app.core.constants import (
    AIPlanStatus,
    ApprovalStatus,
    ExecutionStatus,
    IntegrationConnectionStatus,
    IntegrationProvider,
    OrchestrationIntent,
    PlanComplexity,
    ScheduleStatus,
    TriggerType,
)
from app.core.exceptions import DatabaseInitializationError
from app.database.backup_manager import verify_sqlite_integrity
from app.database.initialization import build_alembic_config, initialize_database
from app.database.session import dispose_engine, get_session_factory
from app.main import create_app
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.app_setting import AppSetting
from app.models.conversation import Conversation
from app.models.execution_log import ExecutionLog
from app.models.integration import IntegrationConnection
from app.models.schedule import Schedule
from app.models.workflow import Workflow
from app.schemas.tool import ToolUpdate
from app.security.approval_manager import ApprovalManager
from app.security.credential_manager import (
    CredentialManager,
    WindowsDPAPICredentialStore,
)
from app.security.permission_manager import PermissionManager
from app.services.orchestration_ports import (
    PermissionSecurityEvaluator,
    RegistryToolCatalogAdapter,
)
from app.tools.browser.exceptions import BrowserAutomationError
from app.utils.datetime_utils import utc_now


def _rc_settings(tmp_path: Path, *, name: str = "rc_val.db", app_env: str = "test") -> Settings:
    storage_root = tmp_path / "storage"
    return Settings(
        app_env=app_env,
        debug=False,
        storage_dir=storage_root,
        database_url=f"sqlite:///{(storage_root / 'database' / name).as_posix()}",
        auto_run_migrations=True,
        browser_headless=True,
    )


class _QuietHTMLHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return


def _start_test_html_server(directory: Path) -> tuple[ThreadingHTTPServer, str]:
    handler = functools.partial(_QuietHTMLHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


@pytest.mark.integration
def test_startup_failure_modes_surface_understandable_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inaccessible storage path and migration failure emit clear user-safe diagnostics."""
    blocked_file = tmp_path / "not_a_directory"
    blocked_file.write_text("file blocking mkdir", encoding="utf-8")

    bad_settings = Settings(
        app_env="production",
        debug=False,
        storage_dir=blocked_file,
        auto_run_migrations=True,
    )
    app = create_app(settings=bad_settings)
    captured_err = io.StringIO()
    monkeypatch.setattr(sys, "stderr", captured_err)
    try:
        with pytest.raises(OSError), TestClient(app):
            pass
        assert "PAB_STARTUP_ERROR: Local storage directory is inaccessible" in captured_err.getvalue()
    finally:
        dispose_engine()

    # Verify failed Alembic upgrade triggers pre_migration backup and clear DatabaseInitializationError
    mig_settings = _rc_settings(tmp_path, name="mig_fail.db")
    cfg = build_alembic_config(mig_settings.resolved_database_url)
    mig_settings.resolved_database_path.parent.mkdir(parents=True, exist_ok=True)
    command.upgrade(cfg, "4f5c5be70e7f")
    dispose_engine()

    monkeypatch.setattr(
        "app.database.initialization.command.upgrade",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(CommandError("Simulated migration fault")),
    )
    try:
        with pytest.raises(DatabaseInitializationError) as exc_info:
            initialize_database(mig_settings)
        assert "pre_migration" in str(exc_info.value.details)
        bkp = exc_info.value.details.get("pre_migration_backup")
        assert bkp is not None
        assert (mig_settings.resolved_storage_dir / "backups" / str(bkp)).is_file()
    finally:
        dispose_engine()


@pytest.mark.e2e
def test_phase14_complete_workflows_and_approval_security(tmp_path: Path) -> None:
    """Validate Workflow A (desktop/system), Workflow B (filesystem), and Workflow E (approvals)."""
    settings = _rc_settings(tmp_path, name="workflows_rc.db")
    application = create_app(settings=settings)
    try:
        with TestClient(application) as client:
            assert client.get("/api/v1/health").status_code == 200

            registry = application.state.tool_registry
            perm_mgr = PermissionManager()
            validator = PlanValidator(
                tool_catalog=RegistryToolCatalogAdapter(registry),
                security_evaluator=PermissionSecurityEvaluator(perm_mgr),
                allowed_roots=settings.resolved_allowed_filesystem_roots,
            )
            engine = AutomationEngine(
                tool_registry=registry,
                permission_manager=perm_mgr,
                settings=settings,
            )

            # Workflow A: Windows catalog/process discovery + security path block
            with get_session_factory()() as db:
                # Reject protected system path through PlanValidator
                blocked_outcome = validator.validate(
                    db,
                    AIPlanProposal(
                        summary="Blocked system inspection",
                        requires_clarification=False,
                        estimated_complexity=PlanComplexity.LOW,
                        user_explanation="Should be blocked by PolicyEngine.",
                        steps=[
                            PlanStepProposal(
                                step_id="s_blk",
                                tool_name="filesystem_inspector",
                                description="Attempt reading C:\\Windows\\System32",
                                parameters={"action": "stats", "path": "C:\\Windows\\System32"},
                                depends_on=[],
                            )
                        ],
                    ),
                )
                assert blocked_outcome.has_blocked_steps is True

                # Workflow A: Inspect processes & catalog safely via AutomationEngine
                conv = Conversation(title="Phase 14 Workflow A/B/E")
                db.add(conv)
                db.flush()
                wf_a_steps = [
                    PlanStepProposal(
                        step_id="step_proc",
                        tool_name="process_manager",
                        description="List top active processes",
                        parameters={"action": "list", "limit": 5},
                        depends_on=[],
                    )
                ]
                if sys.platform == "win32":
                    wf_a_steps.append(
                        PlanStepProposal(
                            step_id="step_apps",
                            tool_name="windows_apps",
                            description="Query Windows application catalog",
                            parameters={"action": "list"},
                            depends_on=["step_proc"],
                        )
                    )
                wf_a_outcome = validator.validate(
                    db,
                    AIPlanProposal(
                        summary="Workflow A Desktop & Process Check",
                        requires_clarification=False,
                        estimated_complexity=PlanComplexity.LOW,
                        user_explanation="Verify desktop tools safely",
                        steps=wf_a_steps,
                    ),
                )
                assert wf_a_outcome.is_validated is True
                plan_a = AIPlan(
                    conversation_id=conv.id,
                    intent=OrchestrationIntent.SYSTEM_INFORMATION.value,
                    confidence=1.0,
                    user_request="Run desktop & process check",
                    summary="Workflow A",
                    user_explanation="Run desktop & process check",
                    status=AIPlanStatus.VALIDATED.value,
                    estimated_complexity=PlanComplexity.LOW.value,
                    requires_clarification=False,
                    is_validated=True,
                )
                for step in wf_a_outcome.steps:
                    plan_a.steps.append(
                        AIPlanStep(
                            step_id=step.step_id,
                            sequence=step.sequence,
                            tool_name=step.tool_name,
                            description=step.description,
                            parameters=step.parameters,
                            depends_on=step.depends_on,
                            risk_level=step.risk_level.value,
                            policy_decision=step.policy_decision.value,
                            requires_approval=step.requires_approval,
                            validation_status="valid",
                        )
                    )
                db.add(plan_a)
                db.flush()
                ran_a = asyncio.run(
                    engine.create_execution(db, plan_id=plan_a.id, auto_start=True)
                )
                assert ran_a.status == ExecutionStatus.COMPLETED.value

                # Workflow B & E: Approval rejection then approved batch organization
                org_dir = settings.resolved_storage_dir / "artifacts" / "p14_organize"
                org_dir.mkdir(parents=True, exist_ok=True)
                for fname in ("report.pdf", "notes.txt", "photo.png", "data.json"):
                    (org_dir / fname).write_text("sample", encoding="utf-8")

                # Enable filesystem_organizer explicitly (disabled by default for least privilege)
                registry.update_record(db, "filesystem_organizer", ToolUpdate(enabled=True))
                org_outcome = validator.validate(
                    db,
                    AIPlanProposal(
                        summary="Organize test folder",
                        requires_clarification=False,
                        estimated_complexity=PlanComplexity.MEDIUM,
                        user_explanation="Organize p14 test files into category folders",
                        steps=[
                            PlanStepProposal(
                                step_id="step_org",
                                tool_name="filesystem_organizer",
                                description="Batch organize confined test files",
                                parameters={"directory": str(org_dir), "collision_policy": "rename"},
                                depends_on=[],
                            )
                        ],
                    ),
                )
                assert org_outcome.is_validated is True
                assert org_outcome.has_approval_required_steps is True

                def _persist_org_plan() -> tuple[AIPlan, ApprovalManager]:
                    p = AIPlan(
                        conversation_id=conv.id,
                        intent=OrchestrationIntent.FILE_OPERATION.value,
                        confidence=1.0,
                        user_request="Organize p14 folder",
                        summary="Organize test folder",
                        user_explanation="Organize files",
                        status=AIPlanStatus.AWAITING_APPROVAL.value,
                        estimated_complexity=PlanComplexity.MEDIUM.value,
                        requires_clarification=False,
                        is_validated=True,
                    )
                    s0 = org_outcome.steps[0]
                    p.steps.append(
                        AIPlanStep(
                            step_id=s0.step_id,
                            sequence=s0.sequence,
                            tool_name=s0.tool_name,
                            description=s0.description,
                            parameters=s0.parameters,
                            depends_on=s0.depends_on,
                            risk_level=s0.risk_level.value,
                            policy_decision=s0.policy_decision.value,
                            requires_approval=True,
                            validation_status="valid",
                        )
                    )
                    db.add(p)
                    db.flush()
                    return p, ApprovalManager()

                # Reject first -> engine queues approval automatically, reject it & verify files stay untouched
                plan_rej, app_mgr = _persist_org_plan()
                ran_rej_init = asyncio.run(
                    engine.create_execution(db, plan_id=plan_rej.id, auto_start=True)
                )
                assert ran_rej_init.status == ExecutionStatus.AWAITING_APPROVAL.value
                rej_approval_id = ran_rej_init.steps[0].approval_id
                assert rej_approval_id is not None
                app_mgr.reject(db, rej_approval_id, reason="Reject test")
                ran_rej = asyncio.run(
                    engine.resume_execution(
                        db,
                        ran_rej_init.id,
                        approval_ids={"step_org": rej_approval_id},
                    )
                )
                assert ran_rej.status != ExecutionStatus.COMPLETED.value
                assert (org_dir / "report.pdf").exists()

                # Approve once -> execute -> verify organized folders and single-use consumption
                plan_ok, _ = _persist_org_plan()
                ran_ok_init = asyncio.run(
                    engine.create_execution(db, plan_id=plan_ok.id, auto_start=True)
                )
                assert ran_ok_init.status == ExecutionStatus.AWAITING_APPROVAL.value
                ok_approval_id = ran_ok_init.steps[0].approval_id
                assert ok_approval_id is not None
                app_mgr.approve(db, ok_approval_id)
                ran_ok = asyncio.run(
                    engine.resume_execution(
                        db,
                        ran_ok_init.id,
                        approval_ids={"step_org": ok_approval_id},
                    )
                )
                assert ran_ok.status == ExecutionStatus.COMPLETED.value
                assert (org_dir / "Documents" / "report.pdf").is_file()
                assert (org_dir / "Images" / "photo.png").is_file()
                assert (org_dir / "Code" / "data.json").is_file()

                ok_row = app_mgr.get(db, ok_approval_id)
                assert ok_row.status == ApprovalStatus.APPROVED.value
                assert ok_row.consumed_at is not None

                # Verify audit logs captured workflow activity
                logs = db.query(ExecutionLog).all()
                assert len(logs) > 0
    finally:
        dispose_engine()


@pytest.mark.e2e
def test_phase14_real_chromium_browser_workflow_ssrf_and_cleanup(tmp_path: Path) -> None:
    """Verify real headless Chromium session, SSRF block, local HTML inspection, screenshot, and close."""
    pytest.importorskip("playwright.sync_api")

    # 1. Verify default strict SSRF blocks loopback HTTP when local network is disabled
    strict_settings = _rc_settings(tmp_path / "strict", name="strict_browser.db")
    strict_app = create_app(settings=strict_settings)
    try:
        with TestClient(strict_app) as strict_client:
            ssrf_mgr = strict_app.state.browser_manager
            created = ssrf_mgr.create_session(session_name="SSRF Verify", headless=True)
            sid = created.session_id
            try:
                with pytest.raises(BrowserAutomationError):
                    ssrf_mgr.navigate(sid, url="http://127.0.0.1:80/secret")
                resp = strict_client.post(
                    "/api/v1/tools/browser_navigate/execute",
                    json={"parameters": {"session_id": str(sid), "url": "http://127.0.0.1:80/secret"}},
                )
                assert resp.status_code in {400, 403, 422}
            finally:
                ssrf_mgr.close_session(sid)
    finally:
        dispose_engine()

    # 2. Verify real headless Chromium against approved local test site + DOM read + screenshot + cleanup
    site_dir = tmp_path / "test_site"
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "index.html").write_text(
        "<!doctype html><html><head><title>RC Browser Target</title></head>"
        "<body><h1>Release Candidate Browser Check</h1><p>Untrusted content test marker</p></body></html>",
        encoding="utf-8",
    )
    server, base_url = _start_test_html_server(site_dir)
    storage_dir = tmp_path / "allow_local" / "storage"
    local_settings = Settings(
        app_env="test",
        debug=False,
        storage_dir=storage_dir,
        database_url=f"sqlite:///{(storage_dir / 'database' / 'browser_rc.db').as_posix()}",
        auto_run_migrations=True,
        browser_headless=True,
        browser_allow_local_network=True,
        browser_allowed_local_hosts=["127.0.0.1"],
    )
    local_app = create_app(settings=local_settings)
    try:
        with TestClient(local_app) as client:
            mgr = local_app.state.browser_manager
            sess = mgr.create_session(session_name="RC Headless Chromium", headless=True)
            nav = mgr.navigate(sess.session_id, url=f"{base_url}/index.html")
            assert "RC Browser Target" in nav["title"]

            content = mgr.get_visible_text(sess.session_id)
            assert content["untrusted_source"] is True
            assert "Release Candidate Browser Check" in content["visible_text"]

            shot = mgr.capture_screenshot(sess.session_id, prefix="rc_shot")
            shot_resp = client.get("/api/v1/browser/artifacts")
            assert shot_resp.status_code == 200
            assert any(item["filename"] == shot["filename"] for item in shot_resp.json()["screenshots"])

            closed = mgr.close_session(sess.session_id)
            assert closed.status == "closed"
            assert [s for s in mgr.list_sessions() if s.status != "closed"] == []
    finally:
        server.shutdown()
        server.server_close()
        dispose_engine()


@pytest.mark.integration
def test_phase14_upgrade_from_phase10_and_dpapi_vault_persistence(tmp_path: Path) -> None:
    """Verify multi-version Alembic upgrade from e6d5701ecdb9 preserves data and DPAPI hides secrets."""
    settings = _rc_settings(tmp_path, name="multi_upgrade.db")
    db_file = settings.resolved_storage_dir / "database" / "multi_upgrade.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    cfg = build_alembic_config(settings.resolved_database_url)

    # Start at Phase 10 revision (before Phase 11 & Phase 13 migrations)
    command.upgrade(cfg, "e6d5701ecdb9")
    pre_settings = Settings(
        app_env="test",
        debug=False,
        storage_dir=settings.resolved_storage_dir,
        database_url=settings.resolved_database_url,
        auto_run_migrations=False,
    )
    initialize_database(pre_settings)

    with get_session_factory()() as db:
        conv = Conversation(title="Legacy Phase 10 Conversation")
        wf = Workflow(
            name="Legacy Phase 10 Workflow",
            description="Preserved workflow",
            definition={"steps": [{"step_id": "s1", "tool_name": "system_info", "parameters": {}}]},
            enabled=True,
        )
        sched = Schedule(
            name="Legacy Phase 10 Schedule",
            description="Preserved schedule",
            workflow_id=None,
            trigger_type=TriggerType.INTERVAL.value,
            trigger_configuration={"minutes": 30},
            timezone="UTC",
            status=ScheduleStatus.PAUSED.value,
            next_run_at=utc_now(),
        )
        conn = IntegrationConnection(
            provider=IntegrationProvider.GITHUB.value,
            account_identifier="legacy-user",
            connection_status=IntegrationConnectionStatus.CONNECTED.value,
            credential_ref="cred-legacy-gh",
            granted_scopes=["read:user"],
        )
        db.add_all(
            [
                conv,
                wf,
                sched,
                conn,
                AppSetting(key="upgrade.marker", value="phase10_value", value_type="string"),
            ]
        )
        db.commit()
    dispose_engine()

    # Now initialize with Phase 14 RC auto-migrations enabled -> upgrades e6d5701ecdb9 -> cf46c05aed63
    initialize_database(settings)
    try:
        backups = list((settings.resolved_storage_dir / "backups").glob("pab-backup-pre_migration-*.db"))
        assert len(backups) == 1
        ok, _ = verify_sqlite_integrity(backups[0])
        assert ok is True

        with get_session_factory()() as db_after:
            assert db_after.query(Conversation).filter_by(title="Legacy Phase 10 Conversation").count() == 1
            assert db_after.query(Workflow).filter_by(name="Legacy Phase 10 Workflow").count() == 1
            assert db_after.query(Schedule).filter_by(name="Legacy Phase 10 Schedule").count() == 1
            assert db_after.query(IntegrationConnection).filter_by(account_identifier="legacy-user").count() == 1
    finally:
        dispose_engine()

    # Verify Windows DPAPI credential vault encrypts secrets at rest and survives reload
    if sys.platform == "win32":
        vault_path = settings.resolved_storage_dir / "dpapi_test.vault"
        cred_mgr_1 = CredentialManager(WindowsDPAPICredentialStore(vault_path))
        cred_mgr_1.set_secret("rc_api_key", "phase14-secret-value-999")
        raw_vault_bytes = vault_path.read_bytes()
        assert b"phase14-secret-value-999" not in raw_vault_bytes

        cred_mgr_2 = CredentialManager(WindowsDPAPICredentialStore(vault_path))
        assert cred_mgr_2.get_secret("rc_api_key") == "phase14-secret-value-999"
        cred_mgr_2.delete_secret("rc_api_key")
        assert cred_mgr_2.get_secret("rc_api_key") is None
