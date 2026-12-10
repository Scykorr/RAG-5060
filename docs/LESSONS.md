## L-49 (2026-12-10) — Judge JSON и пустой ответ на Qwen3

- Даже с `think:false` судья иногда отдаёт текст ответа / «1.0. …» вместо JSON → `judge_status=fallback` (unparseable).
- Пустой `answer=""` не проходит `is_honest_refusal` (нет фраз «не найдено…») → LLM может выставить `correct` ошибочно.
- На факт-вопросах `graph_assist_enabled=1` всё равно даёт `graph_guard=disabled_global`, если нет graph-intent — A/B смотреть по метрикам ответа, не только по guard-строке.
- Eval «Что утверждается во фрагменте?» плохо демонстрирует цитаты; для приёмки нужен classic fact sample.

## L-48 (2026-12-10) — Qdrant wipe + ok metadata → ложный skip_already

- После recreate volumes PG dump оставляет `embedding_status=ok`, Qdrant пуст → skip_already заканчивается за секунды с points=0.
- Нужен `force_reembed` при `points < 0.95 * claimed_ok` (и empty/all-zero collection).
- llama-server embedding: один input > `n_batch` (часто 512) → 500/503 даже при n_ctx=2048; truncate по `min(n_ctx, n_batch)`.
- Health «embedding available» ≠ живой `/v1/embeddings` (WinError 10060 на узел).

## L-47 (2026-12-09) — fastagg 503 без Retry-After часто = overflow контекста

- llama-server ≥400 (в т.ч. «exceeds context» / «ответил 400») fastagg отдаёт как **503 без Retry-After**.
- Слепой retry `1.5*2^n` бесполезен; нужен бюджет от live `context_length` (~6000/8192), ≤4 фрагмента, `num_predict≤1024`, `think:false`.
- 429 / 503+`Retry-After` — ждать заголовок; 503 без него — health, иначе честный `context_overflow` / `unavailable`.
- Версия fastagg на стенде: **1.1.7** (промпт ждал 1.1.4/1.1.5) — защиты RAG всё равно свои.

## L-46 (2026-12-09) — 503 generate ≠ сломанный RAG endpoint

- Tags/health и короткий /api/chat могут быть 200, а полный RAG-generate — 503, когда на кластере перезапускают/гружают модель (или VRAM занят embeddings).
- Не переписывать цепочку endpoint’ов под это: retry + пауза + явное «модель кластера перезапускается».
- Отдельно: recreate compose volumes обнуляет Qdrant при живом PG dump — lexical может жить, dense — нет.
- Уточнение (L-47): часть «стабильных» 503 на полном RAG — overflow, не рестарт.

## L-45 (2026-12-07) — Ollama UnsupportedProtocol ≠ core outage

- With `COMPOSE_PROFILE=core` and empty/invalid `OLLAMA_HOST`, health threw UnsupportedProtocol and flipped `services_ok=false`.
- Off-profile Ollama must be `disabled` and excluded from dependency_errors; only fail when profile includes ollama.

# Lessons

## L-44 (2026-12-07) — fastagg generate 503 blocks chat/quality evidence

- Tags OK but `POST /api/generate` may 503; chat currently raises HTTP 503 instead of extractive fallback — document as blocked and keep unit contracts green.

## L-43 (2026-12-07) — windowed reprocess point-id collision

- `_qdrant_upsert_vectors` keyed points as `chunk:{batch_index}`; windows of 8 rewrote the same IDs → ~1 window of points per doc while metadata said all ok.
- Fix: stable `chunk_id` / absolute `ordinal` in point id; refuse switch unless Qdrant `points >= 0.95 * chunks_ok`.

## L-40 (2026-12-04) — zero_ratio sample ≠ failed without reason

- Sample of 64 vectors can show zero_ratio=0.125 while errors=0; status must be `not_switched`+reason, not opaque `failed`.
- Never upsert zero vectors; retry then mark `embedding_status=empty` and offer empty-only reprocess.

## L-39 (2026-12-04) — ADMIN_PASSWORD must not overwrite DB password

- Upgrade/restart with stale `ADMIN_PASSWORD=admin` used to re-hash admin via bootstrap.
- Rule: env password only creates the first user; DB hash is source of truth thereafter.

## L-38 (2026-12-04) — Quality extractive gold ≠ answer exact-match

- Сравнение ответа с цитатой чанка (часто `# Автор…`) даёт score 0.0 почти всегда.
- Нужны retrieval metrics + token-F1/emb/judge; gold хранить как `{text,chunk_id,document_id}`.

## L-37 (2026-12-04) — LLM judge on Coder may error → zero scores

- Если judge label=`error`, не обнулять quality_score: fallback на blend (F1+emb+hit@5).
- Валидацию метрики сначала гонять без judge.

## L-36 (2026-12-04) — Upgrade may reset admin password to admin

- Live Setup 0.4.0: `rag.env` kept 24-char, DB accepted only `admin`; `admin-password.txt` regenerated.
- Fix bootstrap before public release; always verify login with pre-upgrade password.

## L-35 (2026-12-04) — Entity LLM extract may return empty on Coder

- Keep heuristic `extract_entity_candidates` fallback with chunk quotes as provenance.

## L-34 (2026-12-04) — Extra LLM rewrite blocks the only MVP generation slot

- Q6 LLM rewrite before answer hung/timeout under one-generation MVP.
- Prefer heuristic pronoun rewrite; allow LLM rewrite only for compare/decompose.

## L-31 (2026-12-04) — Upgrade password ≠ clean-install admin/admin

При апгрейде `ADMIN_PASSWORD` из `config\rag.env` сохраняется. Подсказка UI «admin/admin» на апгрейд-инстансе вводит в заблуждение. Чистая установка — `admin`/`admin`.

## L-30 (2026-12-04) — System active_model stale vs health

`AppSetting active_model` / default `qwen3:8b` не равен живой модели fastagg. Подпись модели брать из capabilities / `live_llm_model_ref`.

## L-14 — Model label must match generate

Ответ чата и System должны показывать ту же модель, что вернул generate/health roles.

## L-07 — CHANGELOG must track released minors

Пропуск 0.3.0/0.3.1 в CHANGELOG при VERSION>0.2 ломает аудит. Писать разделы при bump VERSION.


