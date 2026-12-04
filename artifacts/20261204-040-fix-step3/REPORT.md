# Шаг 3 fix — live пароль, Setup, zero-embeddings, SUMMARY

## Git

- `D:/RAG 5060`, ветка `feature/document-graph`
- tags origin: только v0.2.0 / v0.3.0

## 3.1 Live D:\RAG5060

Диагностика: работал только `admin`; 24-символьный из `rag.env` → 401 (`live-login-probes.json`).

Восстановление: `change-password` admin→значение из `rag.env` → login 200 (`live-password-restored.json`).

Бэкап: `D:\RAG5060\backups\fix-step3-20261204-180043` (`live-backup.json`).

Повторный апгрейд:
- Setup `/SILENT` → exit **1**, лог Inno не создался (нет elevation) — `live-setup-exit.txt` → **failed/partial**
- Образ `rag5060-api:0.4.0` пересобран; `compose ... --force-recreate api` на live:
  - login rag.env pw → **200**, admin → **401**
  - docs **1059→1059**
  - bootstrap: `password left unchanged`
  - health 0.4.0, модель Qwen3-Coder…
  - сырьё: `live-after-recreate.json`, `live-before-upgrade.json`

## 3.2 Папка установки

- `DisableDirPage` не задан; добавлено `UsePreviousAppDir=yes` + комментарий в `packaging/rag5060.iss`
- GUI скриншот чистой установки в нестандартную папку — **not_run** (нет интерактивной сессии); поведение Inno по умолчанию: страница на clean, upgrade берёт предыдущий путь

## 3.3 Нулевые эмбеддинги

- `reprocess.py`: retries 2/5/15 с, нули не upsert; `status=not_switched` + `reason` + `ui_message` RU; `where=empty`
- UI: кнопка «Дообработать пустые»
- unit: `pytest-embed-status.txt` — 5 passed
- Полный reprocess 16k на live — не запускался (по ТЗ)

## 3.4 Сборка

- `dist\installer\RAG5060-Setup-0.4.0.exe`
- SHA256: `e8287b9098d5662a0c4e2e4401425c9f447296e58a371e16a9edeab5bc7d5998` (`setup-sha256.txt`)

## Приёмка

| Пункт | Статус | Доказательство |
| --- | --- | --- |
| Live вход | passed | `live-password-restored.json` |
| Live апгрейд/recreate | passed (recreate) / Setup silent failed | `live-after-recreate.json` |
| Папка Setup | partial | iss `UsePreviousAppDir`; GUI not_run |
| Zero embeddings | passed (code+unit) | `reprocess.py`, `pytest-embed-status.txt` |
| Сборка Setup | passed | `setup-sha256.txt` |
| SUMMARY | passed | `reports/SUMMARY.md` |
