"""Phase 13 production readiness tests: persistence across restarts, backups, recovery, and redaction."""

from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.ai.orchestration.plan_validator import PlanValidator
from app.core.config import Settings
from app.core.constants import (
    IntegrationErrorCode,
    IntegrationProvider,
)
from app.core.exceptions import DomainValidationError, NotFoundError
from app.database.backup_manager import (
    create_sqlite_backup,
    get_last_recovery_event,
    get_sqlite_file_from_url,
    restore_sqlite_backup,
    verify_sqlite_integrity,
)
from app.database.initialization import build_alembic_config, initialize_database
from app.database.session import dispose_engine, get_session_factory
from app.integrations import IntegrationManager, register_default_integrations
from app.integrations.exceptions import IntegrationError
from app.main import create_app
from app.models.app_setting import AppSetting
from app.models.conversation import Conversation
from app.security.credential_manager import CredentialManager, InMemoryCredentialStore
from app.security.permission_manager import PermissionManager
from app.services.orchestration_ports import (
    PermissionSecurityEvaluator,
    RegistryToolCatalogAdapter,
)
from app.tools.registry import build_default_tool_registry
from app.workflow_intelligence import WorkflowAnalyzer, WorkflowIntelligenceError
from app.workflow_intelligence.schemas import (
    ReusableWorkflowSaveRequest,
    WorkflowRunRequest,
)


def _make_settings(tmp_path: Path, *, name: str = "p13.db", app_env: str = "test") -> Settings:
    storage_root = tmp_path / "storage"
    return Settings(
        app_env=app_env,
        debug=False,
        storage_dir=storage_root,
        database_url=f"sqlite:///{(storage_root / 'database' / name).as_posix()}",
        auto_run_migrations=True,
        google_oauth_client_id="google-test-client-id",
        google_oauth_client_secret="google-test-client-secret",
        github_oauth_client_id="github-test-client-id",
        github_oauth_client_secret="github-test-client-secret",
    )


@pytest.mark.unit
def test_oauth_state_and_idempotency_survive_simulated_restart(tmp_path: Path) -> None:
    """Verify OAuth CSRF states and integration write idempotency survive manager restarts via SQLite."""
    settings = _make_settings(tmp_path, name="restart_oauth.db")
    initialize_database(settings)
    cred_mgr = CredentialManager(InMemoryCredentialStore())

    try:
        # Process 1 creates OAuth CSRF state and claims an idempotency key
        mgr_before_restart = IntegrationManager(
            settings=settings,
            credential_manager=cred_mgr,
            sleep_fn=lambda _s: None,
        )
        register_default_integrations(mgr_before_restart)

        with get_session_factory()() as db1:
            start = mgr_before_restart.oauth.start_oauth(
                IntegrationProvider.GITHUB,
                origin="http://127.0.0.1:5173",
                db=db1,
            )
            fake_conn_id = uuid4()
            mgr_before_restart.reserve_idempotency_key(
                provider=IntegrationProvider.GITHUB,
                connection_id=fake_conn_id,
                operation="create_issue",
                idempotency_key="issue-key-001",
                db=db1,
            )

        # Simulate complete backend process restart with a brand new IntegrationManager
        mgr_after_restart = IntegrationManager(
            settings=settings,
            credential_manager=cred_mgr,
            sleep_fn=lambda _s: None,
        )
        register_default_integrations(mgr_after_restart)

        def github_handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/login/oauth/access_token":
                return httpx2.Response(
                    200,
                    json={
                        "access_token": "ghu_mock_access_token_xyz",
                        "token_type": "bearer",
                        "scope": "read:user user:email repo",
                    },
                )
            if request.url.path == "/user":
                return httpx2.Response(
                    200,
                    json={"id": 42, "login": "octocat", "name": "Octo Cat"},
                )
            return httpx2.Response(404)

        mgr_after_restart.set_transport_override(
            "github_oauth", httpx2.MockTransport(github_handler)
        )
        mgr_after_restart.set_transport_override(
            "github", httpx2.MockTransport(github_handler)
        )

        with get_session_factory()() as db2:
            conn = mgr_after_restart.oauth.complete_callback(
                db2,
                provider=IntegrationProvider.GITHUB,
                code="gh-code-123",
                state=start.state,
                origin="http://127.0.0.1:5173",
            )
            assert conn.account_identifier == "octocat"

            # Replaying the exact state even after restart must be rejected cleanly
            with pytest.raises(IntegrationError) as replay_exc:
                mgr_after_restart.oauth.complete_callback(
                    db2,
                    provider=IntegrationProvider.GITHUB,
                    code="gh-code-123",
                    state=start.state,
                    origin="http://127.0.0.1:5173",
                )
            assert replay_exc.value.integration_error_code == IntegrationErrorCode.OAUTH_STATE_REPLAYED

            # Duplicate external write with the previously reserved idempotency key must fail
            with pytest.raises(IntegrationError) as dup_exc:
                mgr_after_restart.reserve_idempotency_key(
                    provider=IntegrationProvider.GITHUB,
                    connection_id=fake_conn_id,
                    operation="create_issue",
                    idempotency_key="issue-key-001",
                    db=db2,
                )
            assert dup_exc.value.integration_error_code == IntegrationErrorCode.DUPLICATE_OPERATION_PREVENTED
    finally:
        dispose_engine()


@pytest.mark.integration
def test_automatic_pre_migration_backup_and_data_preservation(tmp_path: Path) -> None:
    """Upgrading from prior revision creates verified pre_migration backup and preserves data."""
    settings = _make_settings(tmp_path, name="upgrade_test.db")
    db_path = settings.resolved_database_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = build_alembic_config(settings.resolved_database_url)

    # Upgrade only up to previous schema revision 4f5c5be70e7f and insert user records
    command.upgrade(cfg, "4f5c5be70e7f")
    old_settings = Settings(
        app_env="test",
        debug=False,
        storage_dir=settings.resolved_storage_dir,
        database_url=settings.resolved_database_url,
        auto_run_migrations=False,
    )
    initialize_database(old_settings)
    with get_session_factory()() as db:
        conv = Conversation(title="Preserved Pre-Upgrade Thread")
        db.add(conv)
        db.flush()
        conv_id = conv.id
        db.add(AppSetting(key="ui.theme_test", value="monochrome", value_type="string"))
        db.commit()
    dispose_engine()

    # Now initialize with auto migrations enabled (4f5c5be70e7f -> cf46c05aed63)
    initialize_database(settings)
    try:
        backups = list((settings.resolved_storage_dir / "backups").glob("pab-backup-pre_migration-*.db"))
        assert len(backups) == 1
        ok, _ = verify_sqlite_integrity(backups[0])
        assert ok is True

        with get_session_factory()() as db_after:
            preserved_conv = db_after.get(Conversation, conv_id)
            assert preserved_conv is not None
            assert preserved_conv.title == "Preserved Pre-Upgrade Thread"
    finally:
        dispose_engine()


@pytest.mark.integration
def test_corrupted_sqlite_quarantine_and_recovery_from_backup(tmp_path: Path) -> None:
    """Corrupted primary DB is quarantined safely without data loss and recovered from healthy backup."""
    settings = _make_settings(tmp_path, name="corrupt_recovery.db")
    initialize_database(settings)
    with get_session_factory()() as db:
        db.add(Conversation(title="Healthy Pre-Corruption Conversation"))
        db.commit()
    dispose_engine()

    backups_dir = settings.resolved_storage_dir / "backups"
    db_file = get_sqlite_file_from_url(settings.resolved_database_url)
    assert db_file is not None
    backup_meta = create_sqlite_backup(
        db_file,
        backups_dir,
        reason="manual",
        verify=True,
    )
    assert backup_meta.integrity_ok is True

    # Corrupt primary SQLite header severely
    db_file.write_bytes(b"CORRUPTED_NOT_A_VALID_SQLITE_HEADER" * 64)
    ok_corrupt, _ = verify_sqlite_integrity(db_file)
    assert ok_corrupt is False

    initialize_database(settings)
    try:
        recovery = get_last_recovery_event()
        assert recovery is not None
        assert recovery["status"] == "restored_from_backup"
        quarantined = list(backups_dir.glob("corrupted-*.db"))
        assert len(quarantined) == 1

        with get_session_factory()() as db_recovered:
            rows = db_recovered.query(Conversation).all()
            assert any(r.title == "Healthy Pre-Corruption Conversation" for r in rows)
    finally:
        dispose_engine()


@pytest.mark.integration
def test_corrupted_sqlite_without_backup_quarantines_and_reinitializes(tmp_path: Path) -> None:
    """Corrupted DB with no healthy backup preserves damaged file and cleanly reinitializes."""
    settings = _make_settings(tmp_path, name="corrupt_no_backup.db")
    db_file = get_sqlite_file_from_url(settings.resolved_database_url)
    assert db_file is not None
    db_file.parent.mkdir(parents=True, exist_ok=True)
    db_file.write_bytes(b"UNRECOVERABLE_CORRUPT_DATA" * 32)

    initialize_database(settings)
    try:
        recovery = get_last_recovery_event()
        assert recovery is not None
        assert recovery["status"] == "reinitialized_after_quarantine"
        quarantined = list((settings.resolved_storage_dir / "backups").glob("corrupted-*.db"))
        assert len(quarantined) == 1
        ok_after, _ = verify_sqlite_integrity(db_file)
        assert ok_after is True
    finally:
        dispose_engine()


@pytest.mark.api
def test_production_app_hides_docs_and_diagnostics_backup_restore_work(tmp_path: Path) -> None:
    """Production app hides OpenAPI/docs, redacts secrets in diagnostics, and restores backups safely."""
    prod_settings = _make_settings(tmp_path, name="prod_api.db", app_env="production")
    assert prod_settings.debug is False
    application = create_app(settings=prod_settings)

    try:
        with TestClient(application) as client:
            assert client.get("/docs").status_code == 404
            assert client.get("/openapi.json").status_code == 404
            root = client.get("/")
            assert root.status_code == 200
            assert "docs" not in root.json()

            # Write a log entry containing sensitive-looking strings to verify diagnostics redaction
            log_file = prod_settings.resolved_log_file
            log_file.parent.mkdir(parents=True, exist_ok=True)
            with log_file.open("a", encoding="utf-8") as handle:
                handle.write("INFO outbound api_key=sk-supersecret1234567890 token=ghp_abc123def456\n")

            diag_resp = client.get("/api/v1/system/diagnostics")
            assert diag_resp.status_code == 200
            diag = diag_resp.json()
            assert diag["environment"] == "production"
            assert diag["database"]["integrity_ok"] is True
            assert diag["database"]["wal_mode"].lower() == "wal"
            assert diag["database"]["foreign_keys"] == 1
            joined_logs = "\n".join(diag["recent_logs"])
            assert "sk-supersecret1234567890" not in joined_logs
            assert "ghp_abc123def456" not in joined_logs

            export_resp = client.get("/api/v1/system/diagnostics/export")
            assert export_resp.status_code == 200
            assert "attachment;" in export_resp.headers["content-disposition"]

            # Create backup, record extra conversation after backup, then restore backup safely
            bkp_resp = client.post("/api/v1/system/backups")
            assert bkp_resp.status_code == 201
            bkp_name = bkp_resp.json()["filename"]

            conv_resp = client.post("/api/v1/conversations", json={"title": "Post-Backup Ephemeral"})
            assert conv_resp.status_code == 201

            list_resp = client.get("/api/v1/system/backups")
            assert list_resp.status_code == 200
            assert any(item["filename"] == bkp_name for item in list_resp.json())

            restore_resp = client.post(f"/api/v1/system/backups/{bkp_name}/restore")
            assert restore_resp.status_code == 200
            assert restore_resp.json()["integrity_ok"] is True
            assert restore_resp.json()["pre_restore_backup"] is not None

            convs_after = client.get("/api/v1/conversations").json()["items"]
            assert not any(c["title"] == "Post-Backup Ephemeral" for c in convs_after)

        # Verify path traversal against restore_sqlite_backup fails strictly
        with pytest.raises((DomainValidationError, NotFoundError)):
            restore_sqlite_backup(prod_settings, "../escape.db")
    finally:
        dispose_engine()


@pytest.mark.unit
def test_parameterized_workflow_overrides_revalidate_schema_and_policy(tmp_path: Path) -> None:
    """Reusable workflow parameter overrides must pass strict schema and policy validation."""
    from app.automation.engine import AutomationEngine

    settings = _make_settings(tmp_path, name="workflow_params.db")
    initialize_database(settings)
    registry = build_default_tool_registry()
    perm_mgr = PermissionManager()
    validator = PlanValidator(
        tool_catalog=RegistryToolCatalogAdapter(registry),
        security_evaluator=PermissionSecurityEvaluator(perm_mgr),
        allowed_roots=settings.resolved_allowed_filesystem_roots,
    )
    analyzer = WorkflowAnalyzer(
        settings=settings,
        plan_validator=validator,
    )
    engine = AutomationEngine(
        tool_registry=registry,
        permission_manager=perm_mgr,
        settings=settings,
    )

    try:
        with get_session_factory()() as db:
            registry.sync_to_database(db)
            wf = analyzer.save_workflow(
                db,
                ReusableWorkflowSaveRequest(
                    name="Parameterized Folder Inspector",
                    description="Inspect safe directory contents",
                    steps=[
                        {
                            "step_id": "step_1",
                            "tool_name": "filesystem_inspector",
                            "description": "Inspect allowed storage folder stats",
                            "parameters": {"action": "stats", "path": str(settings.resolved_storage_dir)},
                            "depends_on": [],
                        }
                    ],
                ),
            )

            # Reject unknown step_id overrides
            with pytest.raises(WorkflowIntelligenceError):
                asyncio.run(
                    analyzer.run_workflow(
                        db,
                        wf.id,
                        automation_engine=engine,
                        payload=WorkflowRunRequest(
                            parameter_overrides={
                                "nonexistent_step": {
                                    "action": "stats",
                                    "path": str(settings.resolved_storage_dir),
                                }
                            }
                        ),
                    )
                )

            # Reject unsafe protected-system override through PolicyEngine
            with pytest.raises(WorkflowIntelligenceError):
                asyncio.run(
                    analyzer.run_workflow(
                        db,
                        wf.id,
                        automation_engine=engine,
                        payload=WorkflowRunRequest(
                            parameter_overrides={
                                "step_1": {"action": "stats", "path": "C:\\Windows\\System32"}
                            }
                        ),
                    )
                )

            # Valid override executes cleanly through AutomationEngine
            target_dir = settings.resolved_storage_dir / "artifacts"
            target_dir.mkdir(parents=True, exist_ok=True)
            result = asyncio.run(
                analyzer.run_workflow(
                    db,
                    wf.id,
                    automation_engine=engine,
                    payload=WorkflowRunRequest(
                        parameter_overrides={"step_1": {"action": "stats", "path": str(target_dir)}}
                    ),
                )
            )
            assert result.status.value == "COMPLETED"
            assert result.completed_steps == 1
    finally:
        dispose_engine()
