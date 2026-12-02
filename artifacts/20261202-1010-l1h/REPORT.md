# RAG-5060 L1h — Windows installer (run-id `20261202-1010-l1h`)

No new API deps; no migrations; no push. Destructive data wipe only via `uninstall.ps1 -RemoveData` with typed `DELETE`.

## Steps PASS/FAIL

| Step | Result | Notes |
| --- | --- | --- |
| 1 Study fastagg UX | **PASS** | `fast_aggregation/scripts/install-windows.ps1` + `integrations/rag5060/start-stack.ps1` — wait-ready, compose profile, clear messages |
| 2 Root layout | **PASS** | `scripts/New-RagRoot.ps1` → `RAG5060\{app,data,inbox,models,backups,logs,config,offline}`; probe `D:\RAG5060-test` (tree in `tree.txt`) |
| 3 Paths from env | **PASS** | `docker-compose.bind.yml` uses `RAG_DATA_ROOT` / `IMPORT_INBOX_HOST` — no hardcoded `D:\` in compose overlay |
| 4 External DB/Qdrant | **PASS** (code) | `docker-compose.external-db.yml` / `external-qdrant.yml` + install-root flags; live external-DB smoke **not_run** on laptop (avoid second heavy stack) |
| 5 Inbox watcher | **PASS** (code) | `apps/api/services/inbox_watcher.py` → processed/failed + sha dedup via folder_import; admin `inbox.watcher` |
| 6 Installer / Setup.cmd | **PASS** | `RAG5060-Setup.cmd` → `scripts/install-root.ps1 -Wizard`; shortcuts; offline `docker load` from `offline\*.tar` |
| 7 start waits fastagg | **PASS** | `scripts/start.ps1` waits up to 60s then degraded message; no silent Ollama |
| 8 move-data / uninstall | **PASS** | `move-data.ps1`, `uninstall.ps1` (data kept unless `-RemoveData` + `DELETE`) |
| 9 Laptop isolated verify | **PARTIAL** | Layout created at `D:\RAG5060-test`; full second compose stack **not_run** (Hard rule: no parallel GPU/compose vs live `rag5060`) |
| 10 Report | **PASS** | This file |

## Установка на 5060 Ti в 5 шагов

1. Установить Docker Desktop + WSL2; поднять **fastagg** (координатор с LLM/embed).
2. Скопировать/клонировать RAG в удобное место; запустить `RAG5060-Setup.cmd` (или `scripts\install-root.ps1 -Wizard`).
3. Указать корень (напр. `D:\RAG5060`), порт UI, встроенная/внешняя БД; дождаться healthy + smoke.
4. Класть документы в `InstallRoot\inbox\` — watcher переносит в `processed\` / `failed\`.
5. Ярлыки на рабочем столе: запуск / стоп / inbox / doctor. Апгрейд: повторный Setup (бэкап без `-v`).

## Commits

Local on `feature/document-graph` (L1h slice after L1g). **Do not push** until asked.

## What to push later

`git push -u origin HEAD` — includes L1g quality + L1h installer files.
