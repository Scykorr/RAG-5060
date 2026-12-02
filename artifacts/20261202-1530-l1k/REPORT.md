# L1k — E2E zero-touch install (REPORT)

**Run-id:** `20261202-1530-l1k`  
**Test root:** `D:\RAG5060-test` · **project:** `rag5060test` · **UI:** `28081`  
**Live stack:** `rag5060` on `28080` — left running throughout.

## S1 Slim payload — PASS

- `packaging/stage-app.ps1` copies only runtime trees (apps/modules/rag/configs/alembic/scripts/packaging/smoke + compose + start/stop).
- Excluded: data, tests, fixtures, samples, Обучение, .cursor, docs, artifacts, .git*, vendor.
- Allowlist: `packaging/payload-allowlist.txt` + `test-payload.ps1` (CI job runs it).
- Evidence: `payload-top-final.txt` — 263 files staged (was full-repo robocopy before).
- Corpus never auto-imported; only `app/smoke/*.txt` for manual inbox drop.

## S2 fail=5 setup_exit=1 — PASS (explained + fixed)

**Who wrote it:** ad-hoc L1j layout probe (not a product script), saved as `artifacts/20261202-1515-l1j/layout-result.txt` = `fail=5 setup_exit=1`.

**Five FAIL paths** (missing after Setup exit 1):

1. `D:\RAG5060-test\app\scripts\windows\Open-Rag.ps1`
2. `…\SystemCheck-Gui.ps1`
3. `…\packaging\install-from-setup.ps1`
4. `…\VERSION`
5. `…\config\rag.env`

**Root cause:** Inno `InitializeWizard` expanded `{app}` before it was initialized (also via `{app}` inside a `{…}` comment). Setup aborted before copying files (`setup-log.txt`: *An attempt was made to expand the "app" constant before it was initialized*).

**Fix:** no `{app}` in InitializeWizard; defaults `D:\RAG5060`; sync from `WizardDirValue` on page change. Rebuilt Setup then exit 0.

## S3 Full install (no SkipStack) — PASS

Evidence files in this folder:

| Check | Result | Artifact |
| --- | --- | --- |
| docker before | live `rag5060-*` only | `docker-ps-before.txt` |
| Setup args | `/DIR=D:\RAG5060-test /UIPORT=28081 /COMPOSEPROJECT=rag5060test` | `setup-args.txt`, `setup-e2e.log` |
| Setup exit | **0** | `setup-exit.txt` |
| rag.env | `COMPOSE_PROJECT_NAME=rag5060test`, `RAG_UI_PORT=28081` | `rag.env.txt` |
| Registry | InstallDir test, UiPort 28081, ComposeProjectName rag5060test | `registry.txt` |
| docker after | `rag5060test-*` **and** live `rag5060-*` | `docker-ps-after.txt` |
| Images | ghcr `0.3.0-dev` missing → **fallback build** (`Image … Built`) | `install.log` |
| Health | ready=true after FASTAGG rewrite to `host.docker.internal` | `health-after-fastagg-fix.json` |
| Smoke chat | found `rag5060-smoke-token-alpha` from inbox | `smoke-chat.json` |
| Inbox | 2 samples → `processed\` | `inbox-processed.txt` |
| Docs search | invoice hit | `docs-search.json` |

**Bug fixed in S3:** host probe wrote `FASTAGG_URL=http://127.0.0.1:11435` (unreachable from containers). Now `ConvertTo-DockerHostUrl` / `Find-FastaggUrl -ForDocker`.

## S4 Upgrade + rollback — PASS (with notes)

### 0.3.0-dev → 0.3.1-dev
- `update.ps1 -LocalSetup` (same path as UI queued apply).
- Data kept: `data\keep-marker.txt`, inbox `processed\sample-*.txt`.
- Health version after rebuild: **0.3.1-dev** (`health-0.3.1.txt`).
- **Bug found:** silent upgrade without `/UIPORT` reset port to 28080 (clashed with live). Fixed: `update.ps1` now passes `/UIPORT=` + `/COMPOSEPROJECT=` from `config\rag.env` / registry.

### Broken 0.3.2-dev → auto rollback
- Payload marker `packaging/FORCE_FAIL_HEALTH` stops compose after up (Inno still exits 0 on [Run] failure).
- Updater waited health → FAIL → robocopy mirror rollback of `app\`.
- Evidence: `update-0.3.2-rollback2.log`, history `rollback:true`, final `VERSION=0.3.1-dev`, `health=0.3.1-dev`, marker intact.
- Live `rag5060` on 28080 still ready=true (`docker-ps-final.txt`).

## S5 Melochi — PASS

- **AppId** unchanged; comment in `rag5060.iss`: fixed since v0.2.0.
- **Autostart:** removed elevated HKCU from `[Registry]`. Task `autostart` runs `packaging/Register-Autostart.ps1` with **`runasoriginaluser`** so HKCU\Run is written for the interactive user who launched Setup (not the UAC admin profile).

## Manual leftovers

- SmartScreen on first exe.
- WSL reboot after first install (if needed).
- GHCR tag push still required for pull-without-build.
- **Ask before wipe:** test **app** uninstall vs keeping `D:\RAG5060-test\data` — not deleted in this run.

## Commits

Local only; no push/tag.
