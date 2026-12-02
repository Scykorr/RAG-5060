# RAG5060 — локальный RAG (RTX 5060 Ti / Windows+Linux)

Один лаунчер поднимает Docker Compose и открывает веб-консоль: документы, чат, хранилище, модели (tag / GGUF / URL), мониторинг сервисов.

Спеки: `ROADMAP_local_RAG_RTX5060Ti_16GB.md`, `CODEX_CURSOR_PROMPT_RTX5060Ti_16GB.md`, ADR `docs/adr/0002-launcher-admin-modelhub.md`.

## Установка на новое устройство (связка с fast_aggregation)

Нужны: Docker + Compose, запущенный **fast_aggregation** (health на `:11435`), диск D: для тяжёлых данных.

### Setup.exe (рекомендуется)

Скачайте `RAG5060-Setup-<версия>.exe` из [GitHub Releases](https://github.com/Scykorr/RAG-5060/releases). Сборка **не подписана** — SmartScreen: «Подробнее» → «Выполнить в любом случае».

Мастер спросит путь (по умолчанию `D:\RAG5060`), папку данных/inbox, fastagg URL, порт UI; затем поднимет Docker core (без Ollama).

Сборка установщика локально/в CI: `packaging/build-installer.ps1` (Inno Setup 6).

### PowerShell (разработка)

```powershell
# 1) поднимите fastagg (координатор / dashboard)
# 2) в корне RAG-5060:
.\scripts\install.ps1
# UI по умолчанию http://127.0.0.1:28080 (если 18080 занят llama-server)
.\scripts\doctor.ps1          # zip-диагностика
.\scripts\start.ps1           # повторный старт без переустановки
.\scripts\update.ps1          # апгрейд из GitHub Release / локального Setup.exe
```

Linux:

```bash
./scripts/install.sh
# или: docker compose -f docker-compose.yml -f docker-compose.fastagg.yml up -d
```

Опции: `-FastaggUrl http://host:11435`, `-ComposeMode docker|wsl`, `-ImportCorpus <папка>`, `-SkipBootstrap`, `-SkipSmoke`, `-WithOllama` (локальный Ollama только без fastagg; с fastagg нужен `-Force`).  
Повторный `install.ps1` **идемпотентен**: `.env` и volumes не затираются (wipe томов — только вручную и по явному согласованию).

### Режимы LLM

| Режим | Как | Ollama-контейнер |
| --- | --- | --- |
| **fastagg** (по умолчанию) | `install.ps1` / `start.ps1` / `docker compose up -d` | не запускается |
| **ollama** (без агрегатора) | `-WithOllama` / `--with-ollama` / `--profile ollama` | да, том `ollamadata` сохраняется |

Если fastagg недоступен и профиль ollama выключен — API **ready**, чат в режиме поиска/extractive; в `/api/health` есть `hints`. Автозапуска Ollama из кода нет.

**Переменные:** в `.env` для режима fastagg задайте только `FASTAGG_URL=http://host.docker.internal:11435` (из контейнера нельзя `127.0.0.1`). `OLLAMA_HOST` оставляйте пустым, кроме профиля ollama. `EMBEDDING_URL` / `EMBEDDING_DEVICE` — только явный override; иначе эмбеддер/реранкер из ролей агрегатора.

**Обновление поверх старой установки:** `install.ps1` сам делает бэкап (`backups/<дата>/`: `.env`, `pg_dump`, список коллекций Qdrant), стоп без `-v`. Схему БД не мигрирует автоматически. После смены embedding — `POST /api/reprocess` или `-ImportCorpus`. Чистый параллельный стек: `-ComposeProjectName rag5060clean`. `-SkipBackup` только явно.

## Обновление

```powershell
.\scripts\update.ps1
# = git pull --ff-only + compose up -d --build + smoke
# данные PostgreSQL/Qdrant/ragdata сохраняются
```

## Быстрый старт (один exe)

1. Установите Docker Engine (+ NVIDIA Container Toolkit) и драйвер NVIDIA.  
   На этом ПК: Docker Engine внутри WSL `Ubuntu-24.04` на диске **D:**.
2. Скопируйте `.env.example` → `.env`, задайте `POSTGRES_PASSWORD`, `ADMIN_PASSWORD`, `SESSION_SECRET`  
   (или сразу `.\scripts\install.ps1` — сгенерирует секреты локально).
3. Запуск:

```text
dist\RAG5060.exe start          # Windows
./dist/RAG5060-linux-amd64 start  # Linux
# или: .\scripts\start.ps1
```

UI: http://127.0.0.1:28080 (или `RAG_UI_PORT`; не конфликтуйте с fastagg/llama на 18080)  
Остановка: `RAG5060 stop` (volumes сохраняются).

## Диски (текущий ПК)

- **C:** только Windows, ≥50 ГБ свободно.
- **D:** WSL VHDX, Docker root, модели, volumes (`D:\RAG5060\…`).

## Стек

PostgreSQL · Valkey · Qdrant · FastAPI · nginx UI · LLM через **fast_aggregation** (по умолчанию) или опциональный **Ollama** (`--profile ollama`)

## Сборка лаунчера

```bash
./scripts/build-launcher.sh
```

## Portable / offline pack

```bash
./scripts/export-offline-images.sh   # → dist/offline-images/*.tar + load-images.sh
```

Перенос: лаунчер + `docker-compose.yml` + `configs/` + `.env.example` + `apps/web/` + offline images. На целевой машине: `load-images.sh`, скопировать `.env`, `RAG5060 start`.

## Ручной compose (без лаунчера)

```bash
wsl -d Ubuntu-24.04
cd "/mnt/d/RAG 5060"   # или путь к репозиторию
sudo docker compose -f docker-compose.yml -f docker-compose.fastagg.yml up -d --build
# локальный Ollama только если нет fastagg:
# sudo docker compose -f docker-compose.yml -f docker-compose.fastagg.yml --profile ollama up -d
```
