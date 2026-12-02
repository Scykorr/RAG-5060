# Fastagg installer notes (L1i Step 0)

Source: `D:\programms\fast_aggregation\fast_aggregation` @ `cursor/lan-llm-mvp-7fd0` / `f59bdf7`.

## Build chain

| Piece | Tool | Output |
| --- | --- | --- |
| App binary | PyInstaller (`packaging/fastagg.spec`) | `dist/fastagg.exe` |
| Setup | Inno Setup 6 (`packaging/fastagg.iss`, `fastagg-cuda.iss` via `#define BundleCuda` + `#include`) | `dist/installer/fastagg-setup-*.exe` |
| CI | `.github/workflows/windows-installer.yml` on `windows-latest` | artifact always; GH Release on `v*` tags |

## Workflow pattern

1. checkout → setup-python → pip install package + pyinstaller  
2. Stamp version into `GITHUB_ENV` (file / full / product / windows quad) from run number  
3. `pyinstaller …` → `packaging/smoke.ps1` against exe  
4. Download offline llama.cpp zip runtimes into `packaging/runtimes` (+ cuda)  
5. `choco install innosetup` → `ISCC.exe /DMyAppVersion=… packaging\fastagg.iss`  
6. `actions/upload-artifact@v4` always  
7. `softprops/action-gh-release@v2` only when `refs/tags/v*`

## Inno UX / data policy

- Fixed `AppId={{7F3A9C2E-…}}` → upgrade-in-place  
- `PrivilegesRequired=admin`, Russian language, x64, modern wizard  
- Start Menu icons; optional desktop icon; autostart via `HKCU\...\Run`  
- User data / runtimes under `%USERPROFILE%\.fast_aggregation\…` with `uninsneveruninstall`  
- Firewall rules in `[Run]` / `[UninstallRun]`  
- RAG helper: `integrations/rag5060/start-stack.ps1` + compose overlay (fastagg-owned path)

## What RAG5060 repeats (no PyInstaller)

- Same Inno + choco ISCC + `/D` version defines + artifact + gh-release on tags  
- Fixed AppId, Russian, admin, Start Menu shortcuts, optional HKCU Run  
- Data outside `{app}` payload: `data\`, `inbox\`, `config\` with `uninsneveruninstall`  
- Post-install PowerShell does docker compose (app lives in containers)  
- SHA256SUMS (extra vs fastagg)  
- fastagg `start-stack.ps1` should later call installed RAG via `HKLM\Software\RAG5060\InstallDir` (RAG owns scripts; **do not change fastagg in this slice** — document only)
