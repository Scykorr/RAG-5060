# RAG5060 — локальный RAG (RTX 5060 Ti / Windows+Linux)

Один лаунчер поднимает Docker Compose и открывает веб-консоль: документы, чат, хранилище, модели (tag / GGUF / URL), мониторинг сервисов.

Спеки: `ROADMAP_local_RAG_RTX5060Ti_16GB.md`, `CODEX_CURSOR_PROMPT_RTX5060Ti_16GB.md`, ADR `docs/adr/0002-launcher-admin-modelhub.md`.

## Установка на новое устройство (связка с fast_aggregation)

Нужны: Docker + Compose, запущенный **fast_aggregation** (health на `:11435`), диск D: для тяжёлых данных.

```powershell
# 1) поднимите fastagg (координатор / dashboard)
# 2) в корне RAG-5060:
.\scripts\install.ps1
# UI по умолчанию http://127.0.0.1:28080 (если 18080 занят llama-server)
.\scripts\doctor.ps1          # zip-диагностика
.\scripts\start.ps1           # повторный старт без переустановки
```

Linux:

```bash
./scripts/install.sh
./scripts/start.ps1   # или: docker compose -f docker-compose.yml -f docker-compose.fastagg.yml --profile core up -d
```

Опции: `-FastaggUrl http://host:11435`, `-ComposeMode docker|wsl`, `-ImportCorpus <папка>`, `-SkipBootstrap`, `-SkipSmoke`.  
Повторный `install.ps1` **идемпотентен**: `.env` и volumes не затираются (wipe томов — только вручную и по явному согласованию).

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

PostgreSQL · Valkey · Qdrant · Ollama (GPU) · FastAPI · nginx UI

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
cd "/mnt/d/RAG 5060"
sudo docker compose --profile core up -d --build
```
