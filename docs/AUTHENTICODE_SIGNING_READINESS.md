# Windows Authenticode Code Signing Readiness (`0.14.0-rc.1`)

| Verification Item | Status | Observed Host / Repo Finding |
| --- | --- | --- |
| **Host Code-Signing Certificate** | **BLOCKED** | Zero certificates found in `Cert:\CurrentUser\My` and `Cert:\LocalMachine\My` |
| **Windows SDK `signtool.exe`** | **BLOCKED** | Not installed in `C:\Program Files (x86)\Windows Kits\10\bin\` on host |
| **Installer Signature Status** | **NOT SIGNED (`NotSigned`)** | `Get-AuthenticodeSignature` reports `NotSigned` (`184,115,636` bytes, SHA-256 `51B1DDEF9DF68AC51D01790673827A8A4717679159924F41B80F73F0C993602A`) |
| **Packaging Hook Readiness** | **PARTIAL (Documented & Isolated)** | `desktop/electron-builder.yml` sets `signExecutable: false` (`electron-builder` v26) to keep PE icon & `VersionInfo` metadata applied cleanly while skipping signing; CI workflow `.github/workflows/windows-release.yml` ready for optional CSC secret wiring |

---

## 1. Current Packaging Configuration (`desktop/electron-builder.yml`)

Currently `win.signExecutable: false` is configured so unauthenticated local builds and PR checks apply EXE resources (`ProductName`, `FileVersion`, icon) cleanly without failing on missing Windows CSC certificates. End-users running an unsigned `Personal-Automation-Bot-Setup.exe` will receive a standard Windows Defender SmartScreen warning (*Unknown Publisher*).

---

## 2. CI / Production Certificate Wiring Steps

When an organization **Authenticode Code Signing Certificate** (OV or EV `.pfx` / cloud HSM token via Azure Trusted Signing or DigiCert KeyLocker) is procured:

1. **Store Secrets Securely in GitHub Actions Repository/Environment Secrets** *(never commit `.pfx` or passwords to Git)*:
   - `WIN_CSC_LINK` (base64-encoded `.pfx` or HSM provider reference)
   - `WIN_CSC_KEY_PASSWORD` (certificate passphrase)
2. **Sign Both Inner Native Binaries AND the NSIS Installer**:
   - First sign `backend\dist\pab-backend\pab-backend.exe` (and custom app EXEs inside `win-unpacked`) with SHA-256 RFC 3161 timestamping (`http://timestamp.digicert.com`):
     ```powershell
     signtool.exe sign /fd SHA256 /td SHA256 /tr http://timestamp.digicert.com /f cert.pfx /p $env:WIN_CSC_KEY_PASSWORD backend\dist\pab-backend\pab-backend.exe
     ```
   - Enable `CSC_LINK` / `CSC_KEY_PASSWORD` and remove `signExecutable: false` (or set `signExecutable: true` / `win.signtoolOptions`) in `desktop/electron-builder.yml` so Electron Builder automatically signs `Personal Automation Bot.exe` and `Personal-Automation-Bot-Setup.exe`.
3. **Post-Build Signature Verification Gate**:
   ```powershell
   Get-AuthenticodeSignature desktop\release\win-unpacked\"Personal Automation Bot.exe", `
                               desktop\release\win-unpacked\resources\backend\pab-backend.exe, `
                               desktop\release\Personal-Automation-Bot-Setup.exe |
     Format-Table Path, Status, StatusMessage
   ```
   All three targets must report `Status : Valid`.
4. **Update `Personal-Automation-Bot-Setup.exe.sha256`** after Authenticode signing (signing modifies PE headers/checksums).
