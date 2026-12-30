"""Unit tests for Phase 8 browser security, confined storage, registry, and interaction guards."""

from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.core.constants import BrowserErrorCode, PolicyDecision, RiskLevel, ToolCategory
from app.models.browser_session import BrowserSessionRecord
from app.security.policy_engine import PolicyEngine
from app.security.risk_classifier import RiskClassifier
from app.tools.browser.browser_factory import PlaywrightActorRuntime
from app.tools.browser.browser_registry import BrowserRegistry
from app.tools.browser.browser_security import (
    BrowserSecurityService,
    is_sensitive_action_target,
    is_sensitive_form_field,
)
from app.tools.browser.browser_session import BrowserSession
from app.tools.browser.browser_storage import BrowserStorageService
from app.tools.browser.element_locator import BrowserElementLocatorService
from app.tools.browser.exceptions import BrowserAutomationError
from app.tools.browser.interaction import BrowserInteractionService
from app.tools.browser.schemas import BrowserLocatorSpec


def _public_dns(_hostname: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


@pytest.mark.unit
def test_browser_security_url_and_ssrf_controls() -> None:
    svc = BrowserSecurityService(dns_resolver=_public_dns)
    assert svc.validate_navigation_url("https://example.com/docs?q=test") == "https://example.com/docs?q=test"

    blocked_cases = [
        ("file:///etc/passwd", BrowserErrorCode.NAVIGATION_BLOCKED),
        ("javascript:alert(1)", BrowserErrorCode.NAVIGATION_BLOCKED),
        ("data:text/html,<h1>x</h1>", BrowserErrorCode.NAVIGATION_BLOCKED),
        ("chrome://settings", BrowserErrorCode.NAVIGATION_BLOCKED),
        ("devtools://devtools/bundled/inspector.html", BrowserErrorCode.NAVIGATION_BLOCKED),
        ("https://user:secret@example.com/", BrowserErrorCode.NAVIGATION_BLOCKED),
        ("http://localhost:8000/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://127.0.0.1:8000/api/v1/settings", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://[::1]:8000/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://10.0.0.5/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://172.16.0.10/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://192.168.1.1/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://100.64.0.1/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://169.254.169.254/latest/meta-data/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://metadata.google.internal/computeMetadata/v1/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://[fd00:ec2::254]/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://2130706433/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://0x7f000001/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://0177.0.0.1/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://127.1/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://[::ffff:127.0.0.1]/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://[::ffff:169.254.169.254]/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
        ("http://[::ffff:10.0.0.1]/", BrowserErrorCode.PRIVATE_NETWORK_BLOCKED),
    ]
    for url, expected_code in blocked_cases:
        with pytest.raises(BrowserAutomationError) as exc_info:
            svc.validate_navigation_url(url)
        assert exc_info.value.browser_error_code == expected_code

    # Redirect variant sets REDIRECT_BLOCKED
    with pytest.raises(BrowserAutomationError) as redir_exc:
        svc.validate_navigation_url("http://127.0.0.1:8000/", is_redirect=True)
    assert redir_exc.value.browser_error_code == BrowserErrorCode.REDIRECT_BLOCKED

    # DNS rebinding defense: external hostname resolving to loopback or link-local IP
    rebind_svc = BrowserSecurityService(dns_resolver=lambda _h, _p: ["127.0.0.1"])
    with pytest.raises(BrowserAutomationError) as rebind_exc:
        rebind_svc.validate_navigation_url("https://rebind.evil.test/")
    assert rebind_exc.value.browser_error_code == BrowserErrorCode.PRIVATE_NETWORK_BLOCKED

    # Explicit local opt-in still protects cloud metadata & non-opted private IPs
    local_svc = BrowserSecurityService(allowed_local_hosts=["127.0.0.1"], dns_resolver=_public_dns)
    assert local_svc.validate_navigation_url("http://127.0.0.1:9000/") == "http://127.0.0.1:9000/"
    for disallowed_with_local_opt_in in (
        "http://169.254.169.254/",
        "http://192.168.1.50/",
        "http://0x7f000001:9000/",
        "http://2130706433:9000/",
        "http://[::ffff:127.0.0.1]:9000/",
    ):
        with pytest.raises(BrowserAutomationError):
            local_svc.validate_navigation_url(disallowed_with_local_opt_in)


@pytest.mark.unit
def test_sensitive_field_and_action_classifiers() -> None:
    assert is_sensitive_form_field("user_password", "Enter password")
    assert is_sensitive_form_field("cardNumber", "Credit Card")
    assert is_sensitive_form_field("otp_code")
    assert not is_sensitive_form_field("search_query", "Search documentation")

    assert is_sensitive_action_target("Submit Order")
    assert is_sensitive_action_target("Send Message")
    assert is_sensitive_action_target("Save Draft", explicit_submit=True)
    assert not is_sensitive_action_target("Next Page")


@pytest.mark.unit
def test_browser_storage_confinement_and_download_filtering(tmp_path: Path) -> None:
    storage = BrowserStorageService(storage_dir=tmp_path)
    shot = storage.allocate_screenshot_path(image_format="png", prefix="home view")
    assert shot.parent == storage.screenshots_dir
    assert shot.suffix == ".png"

    with pytest.raises(BrowserAutomationError) as bad_fmt:
        storage.allocate_screenshot_path(image_format="bmp")
    assert bad_fmt.value.browser_error_code == BrowserErrorCode.UNSUPPORTED_FILE_TYPE

    for bad_name in ("installer.exe", "run.bat", "script.ps1", "macro.vbs", "link.lnk"):
        with pytest.raises(BrowserAutomationError) as dl_err:
            storage.allocate_download_path(bad_name)
        assert dl_err.value.browser_error_code == BrowserErrorCode.DOWNLOAD_BLOCKED

    with pytest.raises(BrowserAutomationError) as ext_err:
        storage.allocate_download_path("archive.tar.gz")
    assert ext_err.value.browser_error_code == BrowserErrorCode.UNSUPPORTED_FILE_TYPE

    dl1 = storage.allocate_download_path("report.pdf")
    dl1.write_text("first", encoding="utf-8")
    dl2 = storage.allocate_download_path("report.pdf")
    assert dl2.name == "report (1).pdf"

    assert storage.resolve_artifact_for_read("downloads", "report.pdf") == dl1
    with pytest.raises(BrowserAutomationError):
        storage.resolve_artifact_for_read("downloads", "../secret.txt")


class _StubPage:
    url = "https://example.com"

    async def title(self) -> str:
        return "Stub Page"

    def is_closed(self) -> bool:
        return False


class _StubContext:
    def __init__(self) -> None:
        self.last_route_error = None

    def clear_last_route_error(self) -> None:
        self.last_route_error = None


class _StubBrowser:
    pass


@pytest.mark.unit
def test_browser_registry_limits_idle_and_db_persistence(db_session) -> None:
    registry = BrowserRegistry(max_sessions=1)
    sess = BrowserSession(
        session_id=uuid4(),
        session_name="Primary Session",
        headless=True,
        browser=_StubBrowser(),
        isolated_context=_StubContext(),
    )
    sess.register_page(_StubPage())
    registry.add(sess)
    registry.persist_session(db_session, sess)

    db_row = db_session.get(BrowserSessionRecord, sess.session_id)
    assert db_row is not None
    assert db_row.status == "active"
    assert db_row.page_count == 1

    with pytest.raises(BrowserAutomationError) as limit_exc:
        registry.ensure_capacity()
    assert limit_exc.value.browser_error_code == BrowserErrorCode.SESSION_LIMIT_REACHED

    sess.last_activity_at = sess.created_at - timedelta(minutes=30)
    assert len(registry.find_idle_sessions(60.0)) == 1

    sess.mark_disconnected()
    with pytest.raises(BrowserAutomationError) as disc_exc:
        registry.get(sess.session_id)
    assert disc_exc.value.browser_error_code == BrowserErrorCode.SESSION_DISCONNECTED
    assert registry.get(sess.session_id, allow_disconnected=True).session_id == sess.session_id


class _FakeTargetElement:
    def __init__(self, *, visible: bool = True, enabled: bool = True, attrs: dict[str, str] | None = None, text: str = "") -> None:
        self._visible = visible
        self._enabled = enabled
        self._attrs = attrs or {}
        self._text = text
        self.clicked = False
        self.filled_value: str | None = None

    async def is_visible(self) -> bool:
        return self._visible

    async def is_enabled(self) -> bool:
        return self._enabled

    async def get_attribute(self, key: str) -> str | None:
        return self._attrs.get(key)

    async def inner_text(self, **_kwargs: object) -> str:
        return self._text

    async def click(self, **_kwargs: object) -> None:
        self.clicked = True

    async def fill(self, value: str, **_kwargs: object) -> None:
        self.filled_value = value


class _FakeLocator:
    def __init__(self, elements: list[_FakeTargetElement]) -> None:
        self._elements = elements

    async def count(self) -> int:
        return len(self._elements)

    @property
    def first(self) -> _FakeTargetElement:
        return self._elements[0]


class _FakePlaywrightPage(_StubPage):
    def __init__(self, mapping: dict[str, list[_FakeTargetElement]]) -> None:
        self._mapping = mapping

    def get_by_label(self, value: str, **_kwargs: object) -> _FakeLocator:
        return _FakeLocator(self._mapping.get(value, []))

    def get_by_text(self, value: str, **_kwargs: object) -> _FakeLocator:
        return _FakeLocator(self._mapping.get(value, []))

    def locator(self, value: str) -> _FakeLocator:
        return _FakeLocator(self._mapping.get(value, []))


@pytest.mark.unit
def test_locator_and_interaction_safety_guards() -> None:
    runtime = PlaywrightActorRuntime()
    try:
        ambiguous_btn = [_FakeTargetElement(text="Item"), _FakeTargetElement(text="Item")]
        hidden_btn = [_FakeTargetElement(visible=False, text="Hidden")]
        disabled_btn = [_FakeTargetElement(enabled=False, text="Disabled")]
        submit_btn = [_FakeTargetElement(attrs={"type": "submit"}, text="Submit Order")]
        pw_input = [_FakeTargetElement(attrs={"type": "password", "name": "pw"})]
        search_input = [_FakeTargetElement(attrs={"type": "text", "name": "q"})]

        fake_page = _FakePlaywrightPage(
            {
                "dup": ambiguous_btn,
                "hidden": hidden_btn,
                "disabled": disabled_btn,
                "Submit Order": submit_btn,
                "pw": pw_input,
                "Search": search_input,
            }
        )
        sess = BrowserSession(
            session_id=uuid4(),
            session_name="Interaction Stub",
            headless=True,
            browser=_StubBrowser(),
            isolated_context=_StubContext(),
        )
        sess.register_page(fake_page)

        loc_svc = BrowserElementLocatorService()
        interaction = BrowserInteractionService(
            locator_service=loc_svc,
            security=BrowserSecurityService(dns_resolver=_public_dns),
        )

        with pytest.raises(BrowserAutomationError) as amb_exc:
            runtime.run_coro(loc_svc.resolve_single_element(fake_page, BrowserLocatorSpec(strategy="css", value="dup")))
        assert amb_exc.value.browser_error_code == BrowserErrorCode.ELEMENT_AMBIGUOUS

        with pytest.raises(BrowserAutomationError) as miss_exc:
            runtime.run_coro(loc_svc.resolve_single_element(fake_page, BrowserLocatorSpec(strategy="css", value="missing")))
        assert miss_exc.value.browser_error_code == BrowserErrorCode.ELEMENT_NOT_FOUND

        with pytest.raises(BrowserAutomationError) as hid_exc:
            runtime.run_coro(loc_svc.resolve_single_element(fake_page, BrowserLocatorSpec(strategy="css", value="hidden")))
        assert hid_exc.value.browser_error_code == BrowserErrorCode.ELEMENT_NOT_VISIBLE

        with pytest.raises(BrowserAutomationError) as dis_exc:
            runtime.run_coro(
                loc_svc.resolve_single_element(
                    fake_page, BrowserLocatorSpec(strategy="css", value="disabled"), require_enabled=True
                )
            )
        assert dis_exc.value.browser_error_code == BrowserErrorCode.ELEMENT_DISABLED

        # Password fill blocked even on text locator
        with pytest.raises(BrowserAutomationError) as pw_exc:
            runtime.run_coro(
                interaction.fill(sess, locator=BrowserLocatorSpec(strategy="css", value="pw"), value="secret123")
            )
        assert pw_exc.value.browser_error_code == BrowserErrorCode.APPROVAL_REQUIRED
        assert pw_input[0].filled_value is None

        # Non-sensitive fill succeeds
        fill_res = runtime.run_coro(
            interaction.fill(sess, locator=BrowserLocatorSpec(strategy="label", value="Search"), value="playwright")
        )
        assert fill_res["char_count"] == 10
        assert search_input[0].filled_value == "playwright"

        # Submit button blocked without approval, allowed when has_approval=True
        with pytest.raises(BrowserAutomationError) as click_exc:
            runtime.run_coro(
                interaction.click(
                    sess, locator=BrowserLocatorSpec(strategy="text", value="Submit Order"), has_approval=False
                )
            )
        assert click_exc.value.browser_error_code == BrowserErrorCode.APPROVAL_REQUIRED
        assert submit_btn[0].clicked is False

        runtime.run_coro(
            interaction.click(
                sess, locator=BrowserLocatorSpec(strategy="text", value="Submit Order"), has_approval=True
            )
        )
        assert submit_btn[0].clicked is True
    finally:
        runtime.shutdown()


@pytest.mark.unit
def test_browser_risk_and_policy_engine_rules() -> None:
    classifier = RiskClassifier()
    engine = PolicyEngine(
        require_approval_for_high_risk=True,
        allowed_local_hosts=(),
        allow_visible_browser_mode=False,
    )

    dl_risk = classifier.classify(
        tool_name="browser_download",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        parameters={"session_id": str(uuid4()), "url": "https://example.com/report.pdf"},
    )
    assert dl_risk.level == RiskLevel.HIGH
    dl_eval = engine.evaluate(
        tool_name="browser_download",
        tool_enabled=True,
        category=ToolCategory.BROWSER,
        risk=dl_risk,
        parameters={"session_id": str(uuid4()), "url": "https://example.com/report.pdf"},
        allowed_roots=(),
    )
    assert dl_eval.decision == PolicyDecision.REQUIRE_APPROVAL

    exe_eval = engine.evaluate(
        tool_name="browser_download",
        tool_enabled=True,
        category=ToolCategory.BROWSER,
        risk=dl_risk,
        parameters={"session_id": str(uuid4()), "url": "https://example.com/payload.exe"},
        allowed_roots=(),
    )
    assert exe_eval.decision == PolicyDecision.DENY

    pw_params = {
        "session_id": str(uuid4()),
        "locator": {"strategy": "css", "value": "[name='password']"},
        "value": "hunter2",
    }
    pw_risk = classifier.classify(
        tool_name="browser_fill",
        category=ToolCategory.BROWSER,
        default_risk=RiskLevel.MEDIUM,
        parameters=pw_params,
    )
    assert pw_risk.level == RiskLevel.CRITICAL
    pw_eval = engine.evaluate(
        tool_name="browser_fill",
        tool_enabled=True,
        category=ToolCategory.BROWSER,
        risk=pw_risk,
        parameters=pw_params,
        allowed_roots=(),
    )
    assert pw_eval.decision == PolicyDecision.DENY

    visible_eval = engine.evaluate(
        tool_name="browser_create_session",
        tool_enabled=True,
        category=ToolCategory.BROWSER,
        risk=RiskClassifier().classify(
            tool_name="browser_create_session",
            category=ToolCategory.BROWSER,
            default_risk=RiskLevel.MEDIUM,
            parameters={"headless": False},
        ),
        parameters={"headless": False},
        allowed_roots=(),
    )
    assert visible_eval.decision == PolicyDecision.DENY
