"""URL validation, SSRF/private-network/redirect defense, and sensitive field/action guards."""

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlsplit, urlunsplit

from app.core.constants import BrowserErrorCode
from app.tools.browser.exceptions import BrowserAutomationError

_ALLOWED_SCHEMES: frozenset[str] = frozenset({"http", "https"})

_BLOCKED_EXACT_HOSTS: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "169.254.169.254",
        "100.100.100.200",
        "fd00:ec2::254",
    }
)

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")

_SENSITIVE_FIELD_MARKERS: tuple[str, ...] = (
    "password",
    "passwd",
    "passcode",
    "pin",
    "cvv",
    "cvc",
    "card_number",
    "cardnumber",
    "credit_card",
    "ssn",
    "secret",
    "api_key",
    "apikey",
    "otp",
)

_SENSITIVE_ACTION_MARKERS: tuple[str, ...] = (
    "submit",
    "send",
    "publish",
    "post",
    "purchase",
    "buy",
    "checkout",
    "confirm",
    "delete",
    "remove",
    "pay",
    "transfer",
    "authorize",
    "unsubscribe",
    "deactivate",
)


def _default_dns_resolver(hostname: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for _fam, _kind, _proto, _canon, sockaddr in infos:
        if sockaddr and isinstance(sockaddr[0], str):
            ip_str = sockaddr[0].split("%", 1)[0]
            if ip_str not in ips:
                ips.append(ip_str)
    return ips


def _is_non_public_ip(raw_ip: str) -> tuple[bool, str | None]:
    try:
        ip_obj = ipaddress.ip_address(raw_ip.split("%", 1)[0])
    except ValueError:
        return True, "Unparseable IP target."

    while getattr(ip_obj, "ipv4_mapped", None) is not None:
        ip_obj = ip_obj.ipv4_mapped  # type: ignore[assignment]

    if ip_obj.is_loopback:
        return True, f"Loopback address '{ip_obj}' is blocked by default."
    if ip_obj.is_private:
        return True, f"Private network address '{ip_obj}' is blocked."
    if ip_obj.is_link_local:
        return True, f"Link-local or cloud metadata address '{ip_obj}' is blocked."
    if ip_obj.is_multicast:
        return True, f"Multicast address '{ip_obj}' is blocked."
    if ip_obj.is_reserved:
        return True, f"Reserved address '{ip_obj}' is blocked."
    if ip_obj.is_unspecified:
        return True, f"Unspecified address '{ip_obj}' is blocked."
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        return True, f"Carrier-grade NAT address '{ip_obj}' is blocked."
    return False, None


def _try_parse_literal_ip(hostname: str) -> str | None:
    """Detect standard IPv4/IPv6, IPv4-mapped IPv6, integer, hex, octal, and short IPv4 forms."""
    try:
        ip_obj = ipaddress.ip_address(hostname)
        while getattr(ip_obj, "ipv4_mapped", None) is not None:
            ip_obj = ip_obj.ipv4_mapped  # type: ignore[assignment]
        return str(ip_obj)
    except ValueError:
        pass
    try:
        packed = socket.inet_aton(hostname)
        return str(ipaddress.IPv4Address(packed))
    except OSError:
        return None


def sanitize_url_for_display(raw_url: str) -> str:
    """Strip userinfo and mask credential-looking query values before logs/persistence."""
    try:
        parts = urlsplit(raw_url.strip())
    except ValueError:
        return "<invalid-url>"

    netloc = parts.hostname or ""
    if parts.port:
        netloc = f"{netloc}:{parts.port}"
    sanitized = urlunsplit((parts.scheme, netloc, parts.path or "/", "", ""))
    if parts.query:
        sanitized = f"{sanitized}?[query]"
    return sanitized[:1024]


def is_sensitive_form_field(*clues: str | None) -> bool:
    """Return True when input name, label, placeholder, or type indicates passwords/payment data."""
    combined = " ".join(str(c or "").strip().lower() for c in clues)
    return any(marker in combined for marker in _SENSITIVE_FIELD_MARKERS)


def is_sensitive_action_target(*clues: str | None, explicit_submit: bool = False) -> bool:
    """Return True when clicking or key-pressing looks like submission, sending, purchase, or delete."""
    if explicit_submit:
        return True
    combined = " ".join(str(c or "").strip().lower() for c in clues)
    return any(marker in combined for marker in _SENSITIVE_ACTION_MARKERS)


class BrowserSecurityService:
    """Centralized SSRF, DNS-rebinding, redirect, and browser content policy firewall."""

    def __init__(
        self,
        *,
        allowed_local_hosts: tuple[str, ...] | list[str] = (),
        dns_resolver: Callable[[str, int], list[str]] | None = None,
    ) -> None:
        self._allowed_local_hosts = frozenset(h.strip().lower() for h in allowed_local_hosts if h.strip())
        self._dns_resolver = dns_resolver or _default_dns_resolver

    def _raise_blocked(self, code: BrowserErrorCode, message: str, *, url: str) -> None:
        raise BrowserAutomationError(
            code,
            message,
            details={"url": sanitize_url_for_display(url)},
        )

    def validate_navigation_url(
        self,
        raw_url: str,
        *,
        is_redirect: bool = False,
        resolve_dns: bool = True,
    ) -> str:
        """Strictly validate protocol, host, DNS resolution, and non-public IP safety."""
        if not isinstance(raw_url, str) or not raw_url.strip():
            raise BrowserAutomationError(
                BrowserErrorCode.INVALID_URL,
                "Navigation URL cannot be empty.",
            )
        stripped = raw_url.strip()
        if len(stripped) > 2048 or any(ch in stripped for ch in ("\x00", "\r", "\n")):
            raise BrowserAutomationError(
                BrowserErrorCode.INVALID_URL,
                "Navigation URL exceeds length limit or contains control characters.",
            )

        try:
            parsed = urlsplit(stripped)
        except ValueError as exc:
            raise BrowserAutomationError(
                BrowserErrorCode.INVALID_URL,
                "Malformed URL syntax.",
            ) from exc

        scheme = parsed.scheme.lower()
        if not scheme or scheme not in _ALLOWED_SCHEMES:
            code = BrowserErrorCode.REDIRECT_BLOCKED if is_redirect else BrowserErrorCode.NAVIGATION_BLOCKED
            self._raise_blocked(
                code,
                f"Protocol '{scheme or 'none'}://' is blocked; only http:// and https:// are allowed.",
                url=stripped,
            )

        if parsed.username is not None or parsed.password is not None:
            self._raise_blocked(
                BrowserErrorCode.REDIRECT_BLOCKED if is_redirect else BrowserErrorCode.NAVIGATION_BLOCKED,
                "Embedded credentials inside URLs are blocked.",
                url=stripped,
            )

        hostname = (parsed.hostname or "").strip().lower().rstrip(".")
        if not hostname:
            raise BrowserAutomationError(
                BrowserErrorCode.INVALID_URL,
                "URL must specify a valid hostname.",
            )

        port = parsed.port or (443 if scheme == "https" else 80)
        self._validate_host_and_resolve(
            hostname,
            port,
            display_url=stripped,
            is_redirect=is_redirect,
            resolve_dns=resolve_dns,
        )
        return stripped

    def resolve_and_validate_connect_target(
        self,
        host: str,
        port: int,
        *,
        is_redirect: bool = False,
    ) -> str:
        """Resolve a host ONCE at TCP connect() time and return a safe pinned IP literal."""
        clean_host = (host or "").strip().strip("[]").lower().rstrip(".")
        if not clean_host or port < 1 or port > 65535:
            raise BrowserAutomationError(
                BrowserErrorCode.INVALID_URL,
                "Invalid TCP target host or port.",
            )
        return self._validate_host_and_resolve(
            clean_host,
            port,
            display_url=f"tcp://{clean_host}:{port}",
            is_redirect=is_redirect,
            resolve_dns=True,
        )

    def _validate_host_and_resolve(
        self,
        hostname: str,
        port: int,
        *,
        display_url: str,
        is_redirect: bool,
        resolve_dns: bool,
    ) -> str:
        # Explicitly permitted user-configured local dev host (never allows cloud metadata IP)
        is_explicit_local = hostname in self._allowed_local_hosts and hostname not in {
            "169.254.169.254",
            "metadata.google.internal",
            "100.100.100.200",
            "fd00:ec2::254",
        }

        if not is_explicit_local and (
            hostname in _BLOCKED_EXACT_HOSTS
            or hostname.endswith((".localhost", ".local", ".internal"))
        ):
            code = BrowserErrorCode.REDIRECT_BLOCKED if is_redirect else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
            self._raise_blocked(
                code,
                f"Access to internal or metadata host '{hostname}' is blocked.",
                url=display_url,
            )

        # Literal IP & alternative IP representation (hex, octal, integer, IPv4-mapped IPv6) check
        canonical_literal = _try_parse_literal_ip(hostname)
        if canonical_literal is not None:
            blocked, reason = _is_non_public_ip(canonical_literal)
            canonical_opt_in = (
                is_explicit_local
                and canonical_literal == hostname
                and ipaddress.ip_address(canonical_literal).is_loopback
            )
            if blocked and not canonical_opt_in:
                code = (
                    BrowserErrorCode.REDIRECT_BLOCKED
                    if is_redirect
                    else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
                )
                self._raise_blocked(code, reason or "Non-public IP blocked.", url=display_url)
            return canonical_literal

        if not resolve_dns:
            return hostname

        if is_explicit_local:
            resolved_ips = self._dns_resolver(hostname, port)
            for ip_val in resolved_ips:
                blocked, _r = _is_non_public_ip(ip_val)
                if not blocked or ipaddress.ip_address(ip_val).is_loopback:
                    return ip_val
            self._raise_blocked(
                BrowserErrorCode.REDIRECT_BLOCKED if is_redirect else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED,
                f"Configured local host '{hostname}' resolved only to restricted non-loopback address.",
                url=display_url,
            )

        # Resolve DNS to defeat DNS rebinding against internal/loopback/metadata ranges
        try:
            resolved_ips = self._dns_resolver(hostname, port)
        except OSError as exc:
            raise BrowserAutomationError(
                BrowserErrorCode.NAVIGATION_BLOCKED,
                f"Host '{hostname}' could not be resolved safely.",
                details={"hostname": hostname, "reason": str(exc)},
            ) from exc

        if not resolved_ips:
            raise BrowserAutomationError(
                BrowserErrorCode.NAVIGATION_BLOCKED,
                f"Host '{hostname}' returned zero routable addresses.",
                details={"hostname": hostname},
            )

        for ip_val in resolved_ips:
            blocked, reason = _is_non_public_ip(ip_val)
            if blocked:
                code = (
                    BrowserErrorCode.REDIRECT_BLOCKED
                    if is_redirect
                    else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
                )
                self._raise_blocked(
                    code,
                    f"Host '{hostname}' resolved to restricted address ({reason}).",
                    url=display_url,
                )

        return resolved_ips[0]
