"""OAuth 2.0 endpoints, least-privilege scope allowlists, and callback URI validation."""

from dataclasses import dataclass
from urllib.parse import urlparse

from app.core.config import Settings
from app.core.constants import IntegrationErrorCode, IntegrationProvider
from app.integrations.exceptions import IntegrationError

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_ENDPOINT = "https://www.googleapis.com/oauth2/v2/userinfo"

GITHUB_AUTH_ENDPOINT = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_ENDPOINT = "https://github.com/login/oauth/access_token"
GITHUB_API_BASE_URL = "https://api.github.com"

GMAIL_API_BASE_URL = "https://gmail.googleapis.com/gmail/v1"
CALENDAR_API_BASE_URL = "https://www.googleapis.com/calendar/v3"


@dataclass(frozen=True, slots=True)
class ProviderOAuthSpec:
    """Immutable OAuth endpoint and least-privilege scope specification per provider."""

    provider: IntegrationProvider
    display_name: str
    description: str
    oauth_family: str
    auth_url: str
    token_url: str
    revoke_url: str | None
    default_scopes: tuple[str, ...]
    allowed_scopes: tuple[str, ...]


PROVIDER_SPECS: dict[IntegrationProvider, ProviderOAuthSpec] = {
    IntegrationProvider.GMAIL: ProviderOAuthSpec(
        provider=IntegrationProvider.GMAIL,
        display_name="Gmail",
        description="Read, search, organize, draft, and approval-gated email sending via Gmail API.",
        oauth_family="google",
        auth_url=GOOGLE_AUTH_ENDPOINT,
        token_url=GOOGLE_TOKEN_ENDPOINT,
        revoke_url=GOOGLE_REVOKE_ENDPOINT,
        default_scopes=(
            "https://www.googleapis.com/auth/userinfo.email",
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.compose",
            "https://www.googleapis.com/auth/gmail.modify",
        ),
        allowed_scopes=(
            "openid",
            "email",
            "profile",
            "https://www.googleapis.com/auth/userinfo.email",
            "https://www.googleapis.com/auth/userinfo.profile",
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.compose",
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.modify",
        ),
    ),
    IntegrationProvider.GOOGLE_CALENDAR: ProviderOAuthSpec(
        provider=IntegrationProvider.GOOGLE_CALENDAR,
        display_name="Google Calendar",
        description="Inspect schedules, find free slots, and approval-gated event management via Calendar API.",
        oauth_family="google",
        auth_url=GOOGLE_AUTH_ENDPOINT,
        token_url=GOOGLE_TOKEN_ENDPOINT,
        revoke_url=GOOGLE_REVOKE_ENDPOINT,
        default_scopes=(
            "https://www.googleapis.com/auth/userinfo.email",
            "https://www.googleapis.com/auth/calendar.readonly",
            "https://www.googleapis.com/auth/calendar.events",
        ),
        allowed_scopes=(
            "openid",
            "email",
            "profile",
            "https://www.googleapis.com/auth/userinfo.email",
            "https://www.googleapis.com/auth/userinfo.profile",
            "https://www.googleapis.com/auth/calendar.readonly",
            "https://www.googleapis.com/auth/calendar.events",
        ),
    ),
    IntegrationProvider.GITHUB: ProviderOAuthSpec(
        provider=IntegrationProvider.GITHUB,
        display_name="GitHub",
        description="Inspect repositories, issues, commits, and pull requests via GitHub REST API.",
        oauth_family="github",
        auth_url=GITHUB_AUTH_ENDPOINT,
        token_url=GITHUB_TOKEN_ENDPOINT,
        revoke_url=None,
        default_scopes=("read:user", "user:email", "repo"),
        allowed_scopes=("read:user", "user:email", "public_repo", "repo"),
    ),
}


def get_provider_spec(provider: IntegrationProvider) -> ProviderOAuthSpec:
    spec = PROVIDER_SPECS.get(provider)
    if spec is None:
        raise IntegrationError(
            IntegrationErrorCode.PROVIDER_NOT_SUPPORTED,
            f"Unsupported integration provider '{provider}'.",
        )
    return spec


def resolve_oauth_client_credentials(
    settings: Settings,
    provider: IntegrationProvider,
) -> tuple[str | None, str | None, str]:
    """Read OAuth client ID, secret, and redirect URI strictly from environment Settings."""
    if provider in {IntegrationProvider.GMAIL, IntegrationProvider.GOOGLE_CALENDAR}:
        redirect_uri = (
            settings.google_oauth_redirect_uri
            if provider == IntegrationProvider.GMAIL
            else settings.google_calendar_oauth_redirect_uri
        )
        return (
            settings.google_oauth_client_id,
            settings.google_oauth_client_secret,
            redirect_uri,
        )
    return (
        settings.github_oauth_client_id,
        settings.github_oauth_client_secret,
        settings.github_oauth_redirect_uri,
    )


def validate_scopes_least_privilege(
    provider: IntegrationProvider,
    requested: list[str] | None,
) -> list[str]:
    """Reject unknown or unrequested scope escalation outside provider allowlists."""
    spec = get_provider_spec(provider)
    target_scopes = list(spec.default_scopes) if not requested else [s.strip() for s in requested if s.strip()]
    if not target_scopes:
        raise IntegrationError(
            IntegrationErrorCode.INSUFFICIENT_SCOPES,
            "At least one OAuth scope must be requested.",
            provider=provider.value,
        )
    disallowed = [scope for scope in target_scopes if scope not in spec.allowed_scopes]
    if disallowed:
        raise IntegrationError(
            IntegrationErrorCode.INSUFFICIENT_SCOPES,
            f"Requested scopes are outside the least-privilege allowlist: {', '.join(disallowed)}",
            provider=provider.value,
            details={"disallowed_scopes": disallowed},
        )
    # Deduplicate preserving order
    return list(dict.fromkeys(target_scopes))


def validate_callback_redirect_uri(
    redirect_uri: str,
    *,
    settings: Settings,
    provider: IntegrationProvider,
) -> str:
    """Validate callback origin & scheme (HTTPS enforced in production; local loopback allowed in dev/test)."""
    parsed = urlparse(redirect_uri.strip())
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not scheme or not host or not parsed.netloc:
        raise IntegrationError(
            IntegrationErrorCode.OAUTH_ORIGIN_MISMATCH,
            "OAuth redirect_uri must be a complete HTTP(S) URL.",
            provider=provider.value,
        )

    is_prod = settings.app_env.strip().lower() == "production"
    if is_prod and scheme != "https":
        raise IntegrationError(
            IntegrationErrorCode.OAUTH_ORIGIN_MISMATCH,
            "OAuth redirect_uri must use HTTPS in production.",
            provider=provider.value,
        )
    if not is_prod and scheme not in {"http", "https"}:
        raise IntegrationError(
            IntegrationErrorCode.OAUTH_ORIGIN_MISMATCH,
            f"Unsupported OAuth redirect_uri scheme '{scheme}'.",
            provider=provider.value,
        )

    origin = f"{scheme}://{parsed.netloc}".lower()
    allowed_origins = {o.lower().rstrip("/") for o in settings.integration_allowed_redirect_origins}
    if origin not in allowed_origins and not (
        scheme == "http" and host in {"127.0.0.1", "localhost"}
    ):
        raise IntegrationError(
            IntegrationErrorCode.OAUTH_ORIGIN_MISMATCH,
            f"OAuth redirect origin '{origin}' is not permitted by configuration.",
            provider=provider.value,
            details={"origin": origin},
        )
    return redirect_uri.strip()
