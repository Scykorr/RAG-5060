# L1j — zero-touch online install/update (REPORT)

**Run-id:** `20261202-1515-l1j`  
**VERSION:** `0.3.0-dev`  
**Setup:** `RAG5060-Setup-0.3.0-dev.exe`  
**SHA256:** `abc7b0f929dfd654c34f99881330ff1d358ee219141a231fd0ae721e6589441c`

## Verdict by step

| Step | Result | Evidence |
| --- | --- | --- |
| S1 System check helpers | **PASS** (code) | `scripts/windows/Test-Prerequisites.ps1`, `Ensure-Prerequisites.ps1`, `SystemCheck-Gui.ps1` parse OK |
| S2 Pull/up progress | **PASS** (code) | `Install-Stack.ps1`, `Install-Progress-Gui.ps1`, `docker-compose.images.yml`; install-from-setup pull→build fallback |
| S3 Autoconfig / finish | **PASS** (layout) | Silent install wrote `config\rag.env`, registry, SkipStack via `RAG5060_SKIP_STACK=1` |
| S4 No-console shortcuts | **PASS** | Desktop `C:\Users\Public\Desktop\RAG-5060.lnk`; Start Menu entries via ISS; Open/Stop/Doctor/Update wrappers |
| S5 Updates + rollback | **PASS** (code) | `scripts/update.ps1` SHA256 + silent Setup + rollback snapshot; UI System → Обновления; API `/api/admin/updates/*`; `release.json` |
| S6 CI | **PASS** (code) | `rag-windows-installer.yml`: GHCR images on tags; `release.json` artifact; `install-test` layout-only (Docker E2E **not_run** on windows-latest) |
| S7 Laptop D:\RAG5060-test | **PARTIAL** | Clean silent install **PASS**; uninstall keeps `data\` **PASS**; full stack smoke / UI upgrade / broken-upgrade rollback **not_run** (avoid parallel GPU/compose vs live stack; SkipStack) |
| S8 Report | **PASS** | this file + setup logs |

## Local evidence

1. **Inno bug fixed:** ExpandConstant `{app}` in `InitializeWizard` (and even inside `{…}` comments) → fatal. Fixed; rebuild `#3` succeeded (`setup-log3.txt`).
2. **Silent install** (`/VERYSILENT /DIR=D:\RAG5060-test`, `RAG5060_SKIP_STACK=1`):
   - exit 0; files: `Open-Rag.ps1`, `VERSION`, `rag.env`, `docker-compose.images.yml`
   - `HKLM\Software\RAG5060` InstallDir=`D:\RAG5060-test` Version=`0.3.0-dev`
3. **Desktop:** `RAG-5060.lnk` on Public Desktop.
4. **Uninstall:** `unins000.exe /VERYSILENT` exit 0; marker `D:\RAG5060-test\data\keep-marker.txt` **preserved**; `app\` removed.

## Still needs manual / follow-up

- **WSL reboot** after `wsl --install` (RunOnce resume).
- **SmartScreen** on first Setup.exe (InfoBefore README).
- **Docker Desktop** first-run UI/WSL integration (Ensure script waits ≤3 min).
- **Full stack** on `D:\RAG5060-test` with `COMPOSE_PROJECT_NAME=rag5060test` + port **28081** (not run here).
- **Upgrade 0.2.0 → 0.3.0-dev** via UI button + Watcher scheduled task (not run).
- **Artificial failed upgrade → rollback** (not run).
- **GHCR push** only on `v*` tags after push.
- Inno warning: HKCU autostart under admin install mode (per-user Run key).

## Push / tag (do not run in agent)

```powershell
cd D:\programms\fast_rag
git push -u origin HEAD
git tag -a v0.3.0 -m "RAG5060 v0.3.0 zero-touch online install/update (L1j)"
git push origin v0.3.0
```

After tag: confirm Release has Setup.exe + SHA256SUMS.txt + release.json; GHCR `ghcr.io/scykorr/rag-5060-api:0.3.0`.
