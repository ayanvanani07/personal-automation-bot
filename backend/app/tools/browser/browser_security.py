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


_METADATA_OR_UNSPECIFIED_HOSTS: frozenset[str] = frozenset(
    {
        "169.254.169.254",
        "metadata",
        "metadata.google.internal",
        "100.100.100.200",
        "fd00:ec2::254",
        "0.0.0.0",
        "::",
    }
)


def _is_strict_loopback_ip(raw_ip: str) -> bool:
    """Return True strictly for direct IPv4 127.0.0.0/8 or IPv6 ::1 (blocks mapped/private/public)."""
    try:
        ip_obj = ipaddress.ip_address(raw_ip.split("%", 1)[0])
    except ValueError:
        return False
    if getattr(ip_obj, "ipv4_mapped", None) is not None:
        return False
    return bool(ip_obj.is_loopback)


def normalize_allowed_local_hosts(entries: tuple[str, ...] | list[str]) -> frozenset[str]:
    """Validate and narrow configured local-host exceptions (no wildcards, URIs, metadata, or LAN IPs)."""
    normalized: set[str] = set()
    for raw in entries:
        cleaned = str(raw or "").strip().lower().strip("[]").rstrip(".")
        if not cleaned or cleaned in _METADATA_OR_UNSPECIFIED_HOSTS:
            continue
        if cleaned.startswith(".") or "*" in cleaned or any(ch in cleaned for ch in ("/", "?", "#", "@", " ")):
            continue
        if ":" in cleaned:
            # Permit valid IPv6 loopback literal (e.g. '::1'), never host:port shortcuts
            try:
                ip_obj = ipaddress.ip_address(cleaned)
            except ValueError:
                continue
            if getattr(ip_obj, "ipv4_mapped", None) is not None or not ip_obj.is_loopback:
                continue
            normalized.add(str(ip_obj))
            continue

        literal_ip = _try_parse_literal_ip(cleaned)
        if literal_ip is not None:
            # Only canonical loopback literals (e.g. '127.0.0.1') may be opted in, never RFC1918/hex/octal
            if literal_ip != cleaned or not _is_strict_loopback_ip(literal_ip):
                continue
            normalized.add(literal_ip)
            continue

        normalized.add(cleaned)
    return frozenset(normalized)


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
        self._allowed_local_hosts = normalize_allowed_local_hosts(allowed_local_hosts)
        self._dns_resolver = dns_resolver or _default_dns_resolver

    @property
    def allowed_local_hosts(self) -> frozenset[str]:
        return self._allowed_local_hosts

    def is_local_host_allowed(self, raw_host: str) -> bool:
        """Return True only when host explicitly matches a narrowed loopback opt-in entry."""
        clean_host = (raw_host or "").strip().strip("[]").lower().rstrip(".")
        if not clean_host or clean_host in _METADATA_OR_UNSPECIFIED_HOSTS:
            return False
        if clean_host not in self._allowed_local_hosts:
            return False
        canonical_literal = _try_parse_literal_ip(clean_host)
        if canonical_literal is not None:
            return canonical_literal == clean_host and _is_strict_loopback_ip(canonical_literal)
        return True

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
        allow_local_override: bool = True,
        pinned_host_ips: dict[str, frozenset[str]] | None = None,
    ) -> str:
        """Strictly validate protocol, host, DNS resolution, pinning, and non-public IP safety."""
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
            allow_local_override=allow_local_override,
            pinned_host_ips=pinned_host_ips,
        )
        return stripped

    def resolve_and_validate_connect_target(
        self,
        host: str,
        port: int,
        *,
        is_redirect: bool = False,
        allow_local_override: bool = True,
        pinned_host_ips: dict[str, frozenset[str]] | None = None,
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
            allow_local_override=allow_local_override,
            pinned_host_ips=pinned_host_ips,
        )

    def _validate_host_and_resolve(
        self,
        hostname: str,
        port: int,
        *,
        display_url: str,
        is_redirect: bool,
        resolve_dns: bool,
        allow_local_override: bool = True,
        pinned_host_ips: dict[str, frozenset[str]] | None = None,
    ) -> str:
        # Explicitly permitted user-configured local dev host (never allows cloud metadata or public cross-bounce)
        is_explicit_local = allow_local_override and self.is_local_host_allowed(hostname)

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
                and _is_strict_loopback_ip(canonical_literal)
            )
            if blocked and not canonical_opt_in:
                code = (
                    BrowserErrorCode.REDIRECT_BLOCKED
                    if is_redirect
                    else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
                )
                self._raise_blocked(code, reason or "Non-public IP blocked.", url=display_url)
            if pinned_host_ips is not None:
                pinned = pinned_host_ips.get(hostname)
                if pinned is not None and canonical_literal not in pinned:
                    code = BrowserErrorCode.REDIRECT_BLOCKED if is_redirect else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
                    self._raise_blocked(code, f"Host '{hostname}' IP binding changed unexpectedly.", url=display_url)
                pinned_host_ips.setdefault(hostname, frozenset({canonical_literal}))
            return canonical_literal

        if not resolve_dns:
            return hostname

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

        normalized_resolved = tuple(ip_val.split("%", 1)[0] for ip_val in resolved_ips)
        resolved_set = frozenset(normalized_resolved)

        if is_explicit_local:
            # Configured local host MUST resolve STRICTLY to loopback on ALL returned records (no mixed/public rebind!)
            for ip_val in normalized_resolved:
                if not _is_strict_loopback_ip(ip_val):
                    code = (
                        BrowserErrorCode.REDIRECT_BLOCKED
                        if is_redirect
                        else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
                    )
                    self._raise_blocked(
                        code,
                        f"Configured local host '{hostname}' resolved to non-loopback address '{ip_val}'.",
                        url=display_url,
                    )
            if pinned_host_ips is not None:
                pinned = pinned_host_ips.get(hostname)
                if pinned is not None and not resolved_set.issubset(pinned):
                    code = BrowserErrorCode.REDIRECT_BLOCKED if is_redirect else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
                    self._raise_blocked(
                        code,
                        f"DNS resolution for configured local host '{hostname}' changed mid-navigation.",
                        url=display_url,
                    )
                pinned_host_ips.setdefault(hostname, resolved_set)
            # Prefer IPv4 loopback first when dual-stack loopback addresses are present
            return next((ip for ip in normalized_resolved if ":" not in ip), normalized_resolved[0])

        # Public host path: reject ANY non-public IP across all answers AND enforce DNS pin against shifts
        for ip_val in normalized_resolved:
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

        if pinned_host_ips is not None:
            pinned = pinned_host_ips.get(hostname)
            if pinned is not None and not resolved_set.issubset(pinned):
                code = BrowserErrorCode.REDIRECT_BLOCKED if is_redirect else BrowserErrorCode.PRIVATE_NETWORK_BLOCKED
                self._raise_blocked(
                    code,
                    f"DNS resolution for '{hostname}' changed mid-navigation (possible DNS rebinding).",
                    url=display_url,
                )
            pinned_host_ips.setdefault(hostname, resolved_set)

        return normalized_resolved[0]
