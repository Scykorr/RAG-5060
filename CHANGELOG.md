# Changelog

## 0.4.1 — не выпущено
- fix3 step3: live факт-чат/цитаты/top-5/OOC, Q-02 judge control (partial), Q-03 graph A/B без ухудшения фактов, UI-05 quality run start, UI-03 overview nodes>0; SUMMARY статусов 0.4.1.
- fix3 step2: force_reembed при undercount/empty Qdrant; embed batch 16–32; truncate по `n_batch`≤512; sync ingestion_jobs→ready; test2 refill 9385 points switched.
- fix3 step1: бюджет промпта от live `context_length` (~6000/8192), ≤4 фрагмента, `num_predict≤1024`, `think:false`, gen semaphore=1; 429/`Retry-After`, 503 restart vs context_overflow (честный текст); unit coverage.
- fix2: при 503 LLM — повтор с паузой и сообщение «модель кластера перезапускается» (рестарт модели на кластере fastagg); уточнено в fix3 для overflow.
- UI-01: Ollama disabled вне профиля ollama; не портит services_ok.
- UI-02: подсказка Графа по фактическому uto_rebuild.
- UI-03: пустой граф с CTA «Построить темы» и статусом сборки (вариант b).
- UI-04: launcher_hints.ui из RAG_UI_PORT (+ env в compose API).
- R1-verify: Inno PrivilegesRequired=admin + лог при отсутствии elevation; локальный Setup 0.4.0 пересобран.

- EMB-01: честные статусы пересчёта эмбеддингов (`completed` / `completed_with_empty` / `failed`); `zero_ratio` по всей коллекции; нулевые векторы не пишутся; финальный проход по empty; исправление коллизий point-id при оконном upsert; coverage-guard перед переключением коллекции.
- TEST-01: `scripts/run-unit-tests.cmd`, `requirements-dev.txt` / `tests/unit/conftest.py` — полный unit pytest в dev; продакшн-образ без pytest.
- Q-01: типизированный eval-набор (fact/overview/link/dialog) в `gold_answers` без миграций; split seed.
- Q-02: устойчивый разбор JSON LLM-судьи + явный `judge_status=fallback`.
- Q-03: graph-guard по типу вопроса (`AppSetting` policy, допуск −0.02).
- Цитаты: формат документ·раздел·цитата + `quote_verified`; chat `retrieved` top-5.
- UI-05: в System «устарело/не пересчитано» вместо голого 0.0 при stale.

## 0.4.0 — в работе, не выпущено

- B1: восстановлены записи CHANGELOG для 0.3.0 / 0.3.1.
- B2: подпись модели = живая модель fastagg (capabilities), не stale `qwen3:8b` в System.
- B3: алиасы авторов вынесены в `configs/author_aliases.json`.
- R3/C3: повторное обнаружение fastagg в API без правки `rag.env`; авто-reprocess при появлении embedding (capabilities watcher).
- C4: подсказка в UI — порядок reprocess эмбеддингов → Rebuild графа.
- B5: автонабор eval (`method=auto`, ~30–50), шаблоны CSV/JSON, прогресс синтеза; F5 baseline артефакты.
- Q5: lexical BM25-like ranker (stdlib), `LEXICAL_RANKER=bm25|fts` (legacy FTS сохраняется).
- Q6: history-aware rewrite/decomposition (heuristic pronouns; LLM только для сравнений — MVP одна генерация).
- Q7: расширение найденных чанков соседними `ordinal` в бюджете контекста.
- Q8: graph-assist для overview/связей из cached connectivity index.
- Q9: self-check cover + второй круг retrieval; out-of-corpus → «недостаточно данных…».
- F3: сжатие длинной истории чата (`chat_memory.compress_history`) перед rewrite.
- Q1: LLM/heuristic entity overlay (`/api/graph/entities/extract`) + merge по `ENTITY_MERGE_THRESHOLD`.
- Q2: Leiden (`python-igraph`/`leidenalg`) с fallback на Louvain; `/api/admin/system.graph_cluster`.
- Q3: evidence items включают `quote` / `document_id` / `chunk_id`.
- Q4: `GRAPH_AUTO_REBUILD` по умолчанию `true` (инкремент уже в graph_index/topics).
- Q10: системный промпт с форматом по intent (факт/обзор/сравнение/список).
- F1: кликабельные источники в чате + `GET /api/documents/{id}/chunks/{chunk_id}` с подсветкой фрагмента.
- Сборка: локальный `RAG5060-Setup-0.4.0.exe`; Leiden опционально (`requirements-leiden.txt`).
- Quality metric fix: retrieval (hit@k/doc_hit) + RU token-F1 + emb cosine + LLM-judge (fallback blend); eval gold JSONB с chunk/doc ids; UI компоненты score.
- Eval synth: дедуп по norm(q)+document_id, enrich gold, resynth-document, extractive fallback при пустом LLM-ответе в quality loop.
- Известно: на upgrade живой установки пароль БД может сбрасываться на `admin` — чинить до публичного релиза.
- R1: bootstrap не перезаписывает пароль существующего admin из `ADMIN_PASSWORD` (БД — источник истины); change-password sync env best-effort; update.ps1 читает `config\rag.env`.
- R2: опциональный `UPDATE_FEED_URL` / AppSetting `update_feed_url` для локального GitHub-compatible feed.
- Q6: `query_rewrite_mode=heuristic|llm` с LLM-переписыванием и heuristic fallback.
- Dev: `requirements-dev.txt`, `Dockerfile.test` для unit pytest (не в prod-образе).
- Reprocess embeddings: retries/backoff, нули не пишутся, статус `not_switched`+RU сообщение, `where=empty` + кнопка «Дообработать пустые».
- Setup: `UsePreviousAppDir=yes`; локальный `RAG5060-Setup-0.4.0.exe` пересобран.
- Известно: LLM-judge на Qwen3-Coder часто error — primary score идёт через blend F1/emb/retrieval.

## 0.3.1 — G-fix + zero-touch admin + reprocess UI

- G-fix: Install-Progress-Gui больше не зависает на null StandardOutput (`f3d385d`); без stdout-redirect / pipe stall (`520b5af`).
- Install-Stack: локальный API-образ раньше pull GHCR; Wait-RagHealthy после GUI (`6e92db3`).
- Zero-touch пароль: чистая установка `admin`/`admin`; апгрейд сохраняет `ADMIN_PASSWORD` из `config\rag.env` (`972f573`).
- System UI: «Пересчитать эмбеддинги» без повторной загрузки файлов (`1211ead`).
- VERSION 0.3.1; публичный GHCR-тег / GitHub Release для 0.3.1 — не публиковались (локальная сборка).

## 0.3.0 — L1j–L1l Windows Setup + zero-touch online update

- Inno Setup / Setup.exe, SystemCheck GUI, Install-Stack + Progress GUI, UpdateWatch.
- Секреты: RNG ADMIN/POSTGRES/SESSION; reuse на upgrade; `config\admin-password.txt`.
- Chat model из fastagg `llm_model_ref` (вместо stale default).
- Compose overlays, health/discovery fastagg → ollama → none.
- Backups → `{Root}\backups\`; UI System «Обновления».

## 0.2.0 — L1i Windows Setup.exe

- Inno Setup installer (`packaging/rag5060.iss`) with root layout under user-chosen folder.
- GitHub Actions `rag-windows-installer.yml`: build Setup.exe + SHA256SUMS; release on `v*` tags.
- Inbox watcher, bind-mount data overlays, external DB/Qdrant profiles (from L1h).
- Catalog/LLM labels: human-readable Russian titles/authors instead of filename translit.
- SmartScreen: unsigned build — use «Подробнее → Выполнить в любом случае».

## 0.1.0 — L1h / L1g baseline

- Quality gate L1g (citations, support, catalog).
- PowerShell install-root / move-data / uninstall.


