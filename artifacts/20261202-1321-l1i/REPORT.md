# RAG-5060 L1i — Setup.exe + GitHub Releases (run-id `20261202-1321-l1i`)

## Steps PASS/FAIL

| Step | Result | Notes |
| --- | --- | --- |
| 0 Fastagg notes | **PASS** | `fastagg-installer-notes.md` |
| 1 Layout | **PASS** | Installer creates `app/data/inbox/…`; paths from `config/rag.env` via bind overlay |
| 2 Inno Setup | **PASS** | `packaging/rag5060.iss` AppId `{{B7E2A91F-4C38-4D6A-9E1B-8F0C2A5D7E33}}`, wizard pages, Start Menu, HKCU Run, HKLM\Software\RAG5060 |
| 3 Inbox watcher | **PASS** | From L1h (`inbox_watcher.py`) |
| 4 CI workflow | **PASS** | `.github/workflows/rag-windows-installer.yml` |
| 5 update.ps1 | **PASS** | GitHub latest + SHA256 / `-LocalSetup` |
| 6 L1g title tails | **PASS** | Catalog + prompt labels prefer meta/RU titles |
| 7 Laptop full install | **not_run** | Avoid parallel compose vs live stack; CI builds exe |
| 8 Report | **PASS** | This file |

## Named volumes → bind mounts

Текущая live-установка на named volumes (`rag5060_pgdata` и т.д.) **не переносилась**.  
План при желании: stop → `pg_dump` + copy qdrant storage → новый `RAG_DATA_ROOT` → `docker-compose.bind.yml` → restore → smoke. **Спросить перед переносом.**

## Fastagg start-stack (не трогали)

Предложение: `integrations/rag5060/start-stack.ps1` читать `HKLM\Software\RAG5060\InstallDir` / `AppPath` и вызывать `{InstallDir}\app\scripts\start.ps1` вместо собственного compose. Изменения — на стороне fastagg, отдельным PR.

## Push / tag / Release (выполнено)

- Commits: `eec7309` (L1i), `facd804` (CI .env fix)
- Tag: `v0.2.0`
- CI success: https://github.com/Scykorr/RAG-5060/actions/runs/46861288969
- Release: https://github.com/Scykorr/RAG-5060/releases/tag/v0.2.0
  - https://github.com/Scykorr/RAG-5060/releases/download/v0.2.0/RAG5060-Setup-0.2.0.exe
  - https://github.com/Scykorr/RAG-5060/releases/download/v0.2.0/SHA256SUMS.txt

## Установка на 5060 Ti

1. Поднять fastagg.  
2. Скачать `RAG5060-Setup-0.2.0.exe` из Releases (SmartScreen → Подробнее → Выполнить).  
3. Мастер: `D:\RAG5060`, inbox, порт, fastagg.  
4. Дождаться smoke / открыть UI.  
5. Класть файлы в `inbox\`.
