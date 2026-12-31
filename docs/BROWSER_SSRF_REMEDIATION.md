# Browser DNS-Rebinding & Local-Host Exception Remediation (`0.14.0-rc.1`)

## 1. Investigation Summary

Reviewing the residual Phase 15 browser security boundary around `browser_allowed_local_hosts` identified four concrete weaknesses when local development exceptions were enabled:

1. **Public / Mixed DNS Acceptance on Opted-In Local Hosts (`browser_security.py`)**: If a configured local hostname (e.g., `dev.local`) resolved to `["93.184.216.34"]` or a poisoned multi-record response `["127.0.0.1", "169.254.169.254"]` / `["127.0.0.1", "93.184.216.34"]`, the prior loop returned the first public or loopback IP without validating all returned records or restricting opted-in local hosts to loopback (`127.0.0.0/8` / `::1`).
2. **Unfiltered Config Normalization (`config.py`, `browser_security.py`)**: Wildcard/prefix forms (`*.local`, `.internal`), URL shortcuts (`http://localhost:3000`), and non-loopback literal IPs (`10.0.0.1`, `192.168.1.1`) were not stripped by `normalize_allowed_local_hosts()`.
3. **Lack of Cross-Boundary Origin Isolation Across Redirects (`browser_context.py`, `browser_firewall.py`, `navigation.py`)**: When `browser_allowed_local_hosts` permitted `127.0.0.1` or `localhost`, an untrusted public page (`https://public.example/`) redirecting (`302`) or issuing XHR/image subresources toward `http://127.0.0.1:8000` inherited local override permission, and DNS answers were not pinned across preflight -> route -> TCP `connect()`.
4. **WebRTC Non-Proxied UDP Exposure (`browser_factory.py`)**: Chromium lacked `--force-webrtc-ip-handling-policy=disable_non_proxied_udp` alongside SOCKS5 `ConnectionFirewallProxy`.

---

## 2. Implemented Hardening Changes

| Module | Change | Security Effect |
| --- | --- | --- |
| `backend/app/tools/browser/browser_security.py` | Added `normalize_allowed_local_hosts()`, `_is_strict_loopback_ip()`, and `is_local_host_allowed()` | Rejects wildcards, URIs, ports, LAN/CGNAT IPs, metadata hosts, and `::ffff:` mapped aliases in allowlists; restricts opted-in local hostnames strictly to direct loopback IPs across **all** DNS answers. |
| `backend/app/tools/browser/browser_security.py` | Added `allow_local_override` and `pinned_host_ips` to `validate_navigation_url()` and `resolve_and_validate_connect_target()` | Rejects poisoned/non-loopback local resolutions (`OSError` wrapped cleanly) and blocks **any** mid-navigation DNS answer shift (`A -> B`, public or private) during route/socket connect. |
| `backend/app/tools/browser/browser_firewall.py` | Added navigation-scoped `_pinned_host_ips` and `_allow_local_override` state | Enforces identical host-to-IP pinning at the asyncio SOCKS5 TCP `connect()` layer and revokes local override as soon as an external public host is dialed. |
| `backend/app/tools/browser/browser_context.py` & `navigation.py` | Added `begin_navigation(url)` boundary tracking and `_sync_allow_local(False)` | Blocks `public -> private/local` HTTP `3xx` redirects, popups, and subresources even when `browser_allowed_local_hosts` is set; tracks `local -> public -> local` redirect bounce and blocks return into private/local space. |
| `backend/app/tools/browser/browser_factory.py` | Added `--force-webrtc-ip-handling-policy=disable_non_proxied_udp` | Prevents Chromium WebRTC ICE from bypassing the SOCKS5 connection firewall over direct UDP. |
| `backend/app/core/config.py` | Normalized `browser_allowed_local_hosts` entries (`.strip().lower().strip("[]").rstrip(".")`) | Normalizes IPv6 brackets, trailing dots, and casing cleanly on load. |

---

## 3. Regression Test Coverage (`backend/tests/unit/test_phase15_1_browser_ssrf.py`)

Verified via 6 dedicated unit/API tests + 10 existing Phase 8 browser security tests (`16 passed` combined):
- Approved (`localhost`, `dev.local`, `::1`, `127.0.0.1`) vs unapproved local/private/metadata targets.
- Allowlist rejection of `*.local`, `.internal`, `192.168.x`, `10.x`, `100.64.x`, `169.254.169.254`, `0.0.0.0`, `0x7f000001`.
- Poisoned mixed DNS answers (`["127.0.0.1", "169.254.169.254"]`, `["127.0.0.1", "93.184.216.34"]`).
- DNS answer shift detection mid-navigation (`127.0.0.1 -> 127.0.0.2`, `93.184.216.34 -> 198.51.100.44`, `93.184.216.34 -> 127.0.0.1`) via `pinned_host_ips`.
- `Public -> private/local` redirect and subresource blocking (`REDIRECT_BLOCKED`), plus `private -> public` redirect validation and bounce-back blocking (`local -> public -> local`).
- IPv4/IPv6 bypass attempts (`[::ffff:127.0.0.1]`, `[::ffff:7f00:1]`, `[0:0:0:0:0:0:0:1]`, `0x7f000001`, `0177.0.0.1`, `2130706433`).
- Live socket-level `ConnectionFirewallProxy` SOCKS5 dial pinning & `UDP ASSOCIATE` refusal (`0x07`).
