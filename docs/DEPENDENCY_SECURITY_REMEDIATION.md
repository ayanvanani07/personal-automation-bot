# Dependency & Supply-Chain Security Remediation (`0.14.0-rc.1`)

## 1. Vulnerability Reduction Summary

| Audit Scope | Baseline (`Phase 15`) | Post-Remediation (`Phase 15.1`) | Delta |
| --- | --- | --- | --- |
| **Production Frontend (`npm audit --omit=dev`)** | `0` vulnerabilities | **`0` vulnerabilities** | Unchanged (`0`) |
| **Critical (Dev/Build)** | `1` (`tar`) | **`0`** | **Eliminated (`-1`)** |
| **High (Dev/Build)** | `13` (`electron`, `extract-zip`, `app-builder-lib`, `builder-util*`, `dmg-builder`, `@electron/rebuild`, `cacache`, `make-fetch-happen`, `node-gyp`, `tar`) | **`0`** | **Eliminated (`-13`)** |
| **Moderate (Dev/Build)** | `5` (`esbuild`, `glob`, `minimatch`, `config-file-ts`, `@electron/universal`) | **`7` (tracked build-tooling-only `minimatch` + `semver`)** | Updated paths |
| **Total Build/Dev Advisories** | **`18–19`** (`468` packages) | **`7`** (`463` packages) | **-11 advisories / Zero Crit & High** |

---

## 2. Controlled Upgrades Applied (`desktop/package.json` & `package-lock.json`)

| Package | Previous | Upgraded | Rationale & Compatibility Impact |
| --- | --- | --- | --- |
| `electron` | `34.5.8` | **`45.8.3`** (`^45.8.3`) | Eliminates 40+ Chromium/Electron vulnerabilities (`<=42.11.15`, `43.x`) and replaces vulnerable `extract-zip@2.0.1` with `@electron-internal/extract-zip@^1.0.1`. Requires Node.js `>= 22.12.0` -> updated `.github/workflows/windows-release.yml` to Node `22`. Added `font-src 'self' data:` in `desktop/index.html` for Chromium 156 CSP font handling. |
| `electron-builder` | `25.1.8` | **`26.18.1`** (`^26.18.0`) | Eliminates `builder-util-runtime` token leak advisory (`<9.7.0`), outdated `app-builder-lib`, `cacache`, `make-fetch-happen`, `node-gyp`, and legacy `glob`. Updated `desktop/electron-builder.yml` from deprecated `signAndEditExecutable: false` to `signExecutable: false` to preserve EXE icon and `VersionInfo` metadata. |
| `esbuild` | `0.24.2` | **`0.25.12`** (`^0.25.12`) | Eliminates `GHSA-67mh-4wv8-2f99` (`<=0.24.2`) and deduplicates cleanly with Vite `6.4.6` (`esbuild: ^0.25.0`). |
| `tar` *(override)* | `6.2.1 -> 7.5.24` | **`8.2.3`** (`overrides: { "tar": "^8.2.3" }`) | Eliminates 30 high/critical `node-tar` symlink & PAX parsing advisories (`<=8.2.0`) required by `node-gyp` / `app-builder-lib` without using unstable alpha `electron-builder@27.0.0-alpha.18`. Verified `app-builder-lib` NSIS builds succeed cleanly. |

*(Removed obsolete `allowScripts` entries `electron@34.5.8` and `esbuild@0.24.2`; updated `allowScripts` to `electron@45.8.3` and `esbuild@0.25.12`. Note: `electron-winstaller@5.4.0` remains script-blocked by `allowScripts` since NSIS does not invoke Squirrel install hooks.)*

---

## 3. Documented Exceptions (Remaining 7 Moderate Advisories)

The 7 remaining `moderate` advisories reported by `npm audit` are **exclusively dev/packaging-time** transitive constraints inside `electron-builder@26.18.1 -> app-builder-lib@26.18.1`:
- **`minimatch` (`7.0.0 - 11.0.7`)**: ReDoS / globparts amplification (`GHSA-g3hv-75wg-m249`, `GHSA-c859-jr93-m5j4`) via `@electron/universal` / `app-builder-lib` (`minimatch@^10.2.5`).
- **`semver` (`7.0.0 - 7.8.5`)**: ReDoS in range parsing (`GHSA-rfgr-cjwv-66j6`) via `app-builder-lib` (`~7.7.3`).

**Why Left Untouched in `0.14.0-rc.1`:**
- Zero of these packages ship in the React production bundle (`npm audit --omit=dev` = `0`) or execute inside `Personal Automation Bot.exe` at runtime.
- Neither receives untrusted user glob/semver expressions (build inputs are static local repo paths).
- Upstream fix in `app-builder-lib@27` currently exists only as pre-release `electron-builder@27.0.0-alpha.18`; `npm audit fix --force` recommends downgrading to `electron-builder@25.1.0`, which reintroduces critical/high vulnerabilities. Track upgrade to `electron-builder@27.x` stable once released.

---

## 4. Python Backend Dependencies (`backend/requirements.txt`)

- `fastapi 0.170.3`, `starlette 1.11.2`, `uvicorn 0.58.0`, `pydantic 2.14.4`, `SQLAlchemy 2.1.10`, `alembic 1.20.1`, `httpx2 2.18.4` (`Tom Christie / pydantic/httpx2`), `playwright 1.66.1`, `APScheduler 3.11.4`, `psutil 7.2.2` verified clean without bundled `.env`/test artifacts.
