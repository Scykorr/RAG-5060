## 2026-12-24 — 0.4.2-part14 (reprocess / payload / measure / citations)

- Здоровый индекс при моргании embedding больше не запускает полный reprocess и не меняет указатель; pending дописываются в активную коллекцию. Upsert всегда пишет filename payload. Общий `measure_subject_mismatch` и сборка resolved citations на round 2. Pytest **426**. Образ test2 `30e23206abbd`.
- Eval graph_off, fastagg 1.1.11+74: testkit ok **0.667**, source **0.964**, refusal **0.778**, FR **0.262**, citation **0.857**; normative ok **0.688**, source **0.950**, refusal **1.000**, FR **0.200**, citation **0.838**. Указатель остался `chunks_v1`. Отчёт `artifacts/part14/PART14_REPORT.md`. Коммит 0.4.2-part14.

## 2026-12-22 — 0.4.2-part13 (model rerank + guard)

- Подключён fastagg `/v1/rerank`; ветка `rerank_mode=model` больше не пропускает rerank и `diversify_chunks`. Общие правки `answer_guard`. Pytest **419**. Образ test2 `3e404780740c`.
- Precheck: `n_ctx=16384`, `total_slots=1`. Pointer после рестарта fastagg съехал на `chunks_bge_m3_Q8_0_1024` и возвращён на `chunks_v1` без reprocess.
- Eval graph_off: testkit ok **0.560**, source **0.917**, refusal **0.889**, FR **0.226**, NGS **10**; 4 вопроса оборвались при кратком отказе LLM. Normative ok **0.675**, source **0.950**, refusal **0.950**, FR **0.138**, NGS **9**. Отчёт `artifacts/part13/PART13_REPORT.md`. Коммит 0.4.2-part13.

## 2026-12-21 — 0.4.2-part11 (grounding / evidence / prompt-echo)

- Общие правки `answer_guard`: заголовок pack, speech-act meta, списки, словесные числительные, echo-head, money-claim, degenerate→extractive. Pytest **402**.
- test2: `pre042p11` (откаты `pre042p8`/`p9`/`p10` сохранены); health 30B/4096/`chunks_v1`. Eval `artifacts/part11/eval_*_p11_mixed_off/`: testkit refusal **1.0**, extractive_on_neg **0**, citation **0.714**, ok **0.500**; normative refusal **1.0**, extractive_on_neg **0**, ok **0.388**. NGS 37→9 / 28→17. Отчёт `artifacts/part11/PART11_REPORT.md`. Push нет.

## 2026-12-21 — 0.4.2-part10 (extractive gate + agentic retrieval)

- `honest_extractive`/evidence: attribute families (`price`/`relative`/`temp_scale`/`count`); excerpt не проходит по одному якорю без атрибута. Двухскоростной цикл: 1 доп. retrieve при `evidence_gate` / `not_found_unspecified` / `no_grounded_sentences`; телеметрия rounds. Pytest **378**.
- test2: `pre042p10` (откаты `pre042p8`/`pre042p9` сохранены); health 30B/4096/`chunks_v1`. Eval `artifacts/part10/eval_*_p10_mixed_off/`: testkit refusal **1.0**, extractive_on_neg **0**, citation **0.488**, ok **0.333**; normative refusal **1.0**, extractive_on_neg **0**, ok **0.225**. Отчёт `artifacts/part10/PART10_REPORT.md`. Push нет.

## 2026-03-21 — 0.4.2-part9 (false-refusal / answer_guard)

- Диагностика p8@mixed FR: grounded_ratio после peel, short copies/continuation, spaced claim-numbers (parametric leak). Правки только в `answer_guard.py` (без ID/корпус-хардкода). Pytest **368**.
- test2: образ `pre042p9` (откат `pre042p8` сохранён); health 30B/4096/`chunks_v1`. Eval `artifacts/part9/eval_*_p9_mixed_off/`: testkit ok **0.310→0.381**, FR **0.679→0.440**, refusal 0.944→0.889; normative ok **0.212→0.312**, FR **0.713→0.512**, refusal 1.0→0.9. Отчёт `artifacts/part9/PART9_REPORT.md`. Push нет.

## 2026-12-14 — 0.4.2-part8 STOP (критерии не выполнены)

- Код `cdd9275`: upsert=`active_collection(db)`; Qdrant prefix filter + payload backfill; intent pins/markers; focus stem/refuse_reason; citation/gold_docs aliases. Pytest **360**. Образ `pre042p8`.
- Eval: testkit prefix `""` как part7-fix — ok **0.488**, source **0.869**, refusal **0.889** (хуже 0.595/0.917/0.944). normative_ — ok **0.300**, source **0.675**, refusal **0.950** (цели роста/1.0 не достигнуты). SUMMARY: `artifacts/part8/SUMMARY_PART8.md`. **STOP** без дальнейших правок. Push нет.

## 2026-12-14 — normative-ru-100 baseline on part7-fix

- verify_qa **PASS**. Индекс на test2: prefix `normative_` (76 docs / 8044 chunks / section 100% / zeros0); testkit 117 не удаляли. Active Qdrant → `chunks_v1` (туда ушёл upsert).
- Eval `artifacts/normative_14b/eval_p7_off/`: refusal_acc **1.0**, false_refusal **0.588**, answerable ok **0.325**, source_hit **0.700**. SUMMARY: `artifacts/normative_14b/SUMMARY_NORMATIVE_14B.md`. Отказы переносятся; answerable слабее testkit. Push нет.

## 2026-12-14 — 0.4.2-part7-fix (focus-gate + short measures)

- Focus-gate после polish: вопросы кто/кем/изобрёл/… требуют grounded-имя в ответе. Короткие числа любой длины + unit; peel без якоря → «Полный ответ».
- Pytest **341**. test2 тег `pre042p7fix`; health 14B/8192/emb; 117/1635/zeros0.
- Eval `artifacts/part7/eval_testkit_14b_p7fix_off/`: refusal_acc **0.944**, false_refusal **0.298**, answerable ok **0.595**, source_hit **0.917**. SUMMARY обновлён. Push нет.

## 2026-12-14 — 0.4.2-part7 (answer_guard false refusals)

- Диагностика: `artifacts/part7/GUARD_DIAG.md` — 36×`support_after=0` ≈ один баг **double-gate** (polish exception ≠ validate).
- Фикс общий: validate mirrors polish grounded+cites; short year answers; peel «Полный ответ»; restore `.`; year-in-range `digit_in_text`. Pytest **334**.
- test2: образ `pre042p7`; health 14B/8192/emb; индекс 117/1635/zeros0. Eval `artifacts/part7/eval_testkit_14b_p7_off/`: false_refusal **0.536→0.286**, answerable ok **0.369→0.571**, source_hit **0.917**, refusal_acc **0.944→0.889** (Q097 parametric — побочный эффект фикса; предложен focus-gate, без выкатки). Отчёт `artifacts/part7/SUMMARY_PART7.md`. Push нет.

## 2026-12-12 — 0.4.2-part6-fix (refusal_acc negatives)

- Тег отката `pre042p6fix` → `77a0b93`. HEAD **`9b14418`**. Фикс: после `answer_guard` refuse — только `not_found` (без `honest_extractive`); digit anchors с границами числа + glued `M8`; атрибуты price/ram/depth/relative в evidence/cited gate.
- pytest unit **324 passed**, 0 failed/KI. Eval `artifacts/eval_testkit_p6fix/`: refusal_acc **1.000**, extractive_on_neg **0**, source_hit **0.845**; Q085–Q092 → not_found. Отчёт `artifacts/SUMMARY_REGRESSION_TESTKIT_P6FIX.md`. Push/tag remote нет.

## 2026-12-10 — 0.4.1 fix3 step 3 (live Q metrics + SUMMARY)

- Факт-чат/classic/OOC на test2 **200**; `retrieved` top‑4 + цитаты; budget ok. Артефакты `artifacts/20261209-041-fix3-step3/`.
- Q-02 judge control: **partial** (wrong ok; correct/empty/partial нестабильны). Q-03 A/B факты: без ухудшения. UI-05 run start→running. UI-03 overview **nodes=18**.
- SUMMARY: `_prompts_0.4.1_fix3/reports/SUMMARY.md`. Live не трогали. **Стоп push/tag.**

## 2026-12-10 — 0.4.1 fix3 step 2 (Qdrant refill / skip_already / n_batch)

- Причина пустого Qdrant: wipe томов + PG dump с ok-метаданными; фикс force_reembed + empty/all-zero guard.
- Embedding input cap по `n_batch` (512); empty-pass → **9385** points, `zero_vectors=0`, `switched=true`, jobs pending→0.
- Чат факт **200**. Артефакты `artifacts/20261209-041-fix3-step2/`. Live не трогали. **Стоп push/tag.**

## 2026-12-09 — 0.4.1 fix3 step 1 (token budget / 503 semantics)

- Fastagg **1.1.7**, `context_length=8192`; heavy generate → 503 `llama-server ответил 400` (overflow); light → 200.
- Бюджет от live ctx (~6000/8192), ≤4×≤1000 tok, `num_predict≤1024`, `think:false`, gen sem=1; 429/503+Retry-After vs overflow/health.
- pytest **212 passed**; test2 API rebuild; полный факт-чат **200** (`prompt_tokens=1547`, `fragments=4`). Артефакты `artifacts/20261209-041-fix3-step1/`.
- Live не трогали. **Стоп push/tag.**

## 2026-12-09 — 0.4.1 fix2 step 2 (measurements / UI-03 / SUMMARY)

- Q-02/Q-03/цитаты/UI-05 live: **not_run** (RAG generate 503 «модель кластера перезапускается»).
- UI-03: /api/graph/overview = corpus stats (102 docs, DEGRADED_NO_VECTOR_SEARCH); CTA «Построить темы» на месте; Qdrant пуст.
- SUMMARY: _prompts_0.4.1_fix2/reports/SUMMARY.md. Артефакты rtifacts/20261207-041-fix2-step2/.
- **Стоп:** push/tag/release только Anton.

## 2026-12-09 — 0.4.1 fix2 step 1 (LLM 503 message + pytest)

- Диагностика: health/llm ok; raw fastagg /api/chat+/api/generate 200; RAG факт-чат → 503 с текстом «модель кластера перезапускается» (занятость/рестарт кластера, не выбор URL).
- Минимальный retry 503 с паузой; без multi-endpoint fallback.
- Корпус test2: PG восстановлен из backup; Qdrant пуст (collections=[]), reprocess embedding_pending.
- pytest unit: **199 passed** (rtifacts/20261207-041-fix2-step1/pytest-unit.txt).
- Live не трогали. **Стоп push/tag.**

## 2026-12-07 — 0.4.1 quality step 3 (UI-01…04, R1-verify, SUMMARY)

- UI-01: Ollama `disabled` off-profile `core`; `services_ok=true` on test2 — `artifacts/20261207-041-step3/system-after-ui01.json`.
- UI-02: graph hint from `graph_cluster.auto_rebuild` (true/false probes) — `ui02-auto-rebuild-*.json`.
- UI-03: empty graph CTA «Построить темы» + build status; index missing→ok after rebuild — `ui03-*.json`.
- UI-04: `launcher_hints.ui` from `RAG_UI_PORT` (`:28082` on test2); unit port swap.
- R1: `PrivilegesRequired=admin` + `InitializeSetup` admin log; Setup `RAG5060-Setup-0.4.0.exe` SHA256 in `r1-sha256.txt`; live UAC/test3 upgrade **blocked** (agent cannot accept UAC).
- pytest: `tests/unit/test_admin_system_status.py` + full suite evidence under step3; prod image without pytest.
- Live `:28080` not written. **Стоп:** push/tag/release только Anton.

## 2026-12-07 — 0.4.1 quality step 2 (eval/judge/guard/citations/UI-05)

- Q-01: eval **134** (fact/overview/link/dialog minima ok), manifest+manual 35% — `artifacts/20261207-041-step2/`.
- Q-02: robust judge JSON parser + explicit fallback status; live judge/control **not_run** (fastagg generate 503).
- Q-03: `graph_guard` by type (tol −0.02); A/B live not_run.
- Citations `quote_verified` + chat `retrieved` top-5; UI-05 System «устарело» instead of bare 0.0.
- Live chat sample blocked on LLM 503. **Стоп:** push/tag только Anton.

## 2026-12-07 — 0.4.1 quality step 1 (EMB-01 + TEST-01)

- EMB-01: статусы `completed` / `completed_with_empty` / `failed`; `zero_ratio` полным scroll (`sampled=false`); нули не upsert; финальный empty-pass; point-id по `chunk_id` (фикс коллизий окон); coverage-guard перед switch.
- test2 `:28082`: full reprocess → **9385/9385** points, `zero_ratio=0`, `switched=true`, status=`completed`. Артефакты `artifacts/20261207-041-step1/`.
- TEST-01: `scripts/run-unit-tests.cmd` + `tests/unit/conftest.py`; **178 passed** в dev venv; prod image без pytest.
- VERSION не трогали. **Стоп:** push/tag только Anton.

## 2026-12-04 — 0.4.0 fix step 3 (live password, Setup, zero-embed UX)

- Live: restored rag.env password (admin→401); backup `backups\fix-step3-*`; API recreate with `rag5060-api:0.4.0` keeps password; docs 1059.
- Setup rebuilt SHA256 `e8287b90…`; Inno `UsePreviousAppDir=yes`. Silent Setup exit 1 (elevation) — recreate path used.
- Reprocess: retries, no zero upsert, `not_switched`+RU ui_message, `where=empty` + UI button.
- SUMMARY: `_prompts_0.4.0_fix/reports/SUMMARY.md`. **Стоп:** push/tag только Anton.

## 2026-12-04 — 0.4.0 fix step 2 (R1 password, R2 feed, Q6, pytest)

- R1: bootstrap never rewrites existing admin from ADMIN_PASSWORD; test3 restart proof custom→200 / admin→401.
- R2: `UPDATE_FEED_URL` / AppSetting local GitHub-shaped feed; check+SHA dry-run; apply 0.3→0.4 not_run.
- Q6: `query_rewrite_mode=heuristic|llm` + LLM fallback; compare artifact on test2.
- pytest: `requirements-dev.txt` + per-file results (`pytest-per-file.json`).
- `docs/ROADMAP.md` заполнен. Артефакты: `artifacts/20261204-040-fix-step2/`.

## 2026-12-04 — 0.4.0 fix step 1 (quality metric + eval E2E + A/B)

- Метрика: retrieval hit@k/doc_hit + RU F1 + emb cosine + LLM-judge с fallback blend; gold JSONB chunk/doc ids.
- Валидация 10/10 без judge (`validate_metric_noj.json`); judge на Coder — error → blend.
- Synth идемпотентен (102→102); E2E +3/resynth/delete на test2 `:28082`.
- Baseline/final/graph A/B на 10 id: score ≈0.22–0.23 (fact); graph-guard chat `used_graph=true` с обычным fallback.
- Артефакты: `artifacts/20261204-040-fix-step1/`; отчёт `_prompts_0.4.0_fix/reports/step1.md`.

## 2026-12-04 — 0.4.0 step 5 (Q10/F1 + Setup + R1–R4)

- Q10 intent-aware system prompt; F1 clickable citations + chunk API.
- Setup `RAG5060-Setup-0.4.0.exe` SHA256 `4107751a…`; API image `0.4.0` локально.
- R1: test3 `:28083` clean OK (admin/admin); live upgrade exit 0, version 0.4.0 после recreate; **password preserve FAIL** (login admin/admin).
- R2 not_run; R3/R4 passed; F5 score 0.0 = baseline. SUMMARY в `_prompts_0.4.0/reports/`.
- **Стоп:** push/tag/GHCR только по решению Anton.

## 2026-12-04 — 0.4.0 step 4 (Q1–Q4 graph)

- Leiden clustering + Louvain fallback; entity extract API; evidence quote fields; `GRAPH_AUTO_REBUILD=true`.
- Artifacts: `artifacts/20261204-040-step4/`.

## 2026-12-04 — 0.4.0 step 3 (Q5–Q9 + F3)

- Q5 BM25 + Q6 heuristic rewrite (LLM rewrite только для сравнений) + Q7 neighbor expand + Q8 graph-assist + Q9 cover/self-check + F3 compress_history wired in `chat.py`.
- test2 `:28082` smoke: `artifacts/20261204-040-step3/` (`q6-final`, `q8-overview`, `q9-final`, `step3.json` score 0.0 ≥ baseline 0.0).
- Живая `:28080` не трогалась.

## 2026-12-04 — 0.4.0 step 2 (B5 auto eval + F5 baseline)

- `quality_synth`: fastagg adapter, `method=auto`, limit≈40, progress API, templates JSON/CSV, delete-on-doc-remove.
- test2 `:28082`: synth → **69** auto items; quality run still low score (extractive gold mismatch) — baseline saved for compare.
- Artifacts: `artifacts/20261204-040-step2/` (`baseline.json`, `baseline-answers.md`, `eval-set.json`).

## 2026-12-04 — 0.4.0 step 1 (B1–B3, C3/R3, C4 prep)

- VERSION → **0.4.0** (не выпущено). CHANGELOG: восстановлены `## 0.3.0` / `## 0.3.1`, добавлен `## 0.4.0`.
- B2: `apps/api/services/live_model.py` — System/dispatcher/models/quality/graph labels из live fastagg.
- B3: `configs/author_aliases.json` + `author_catalog.py`; `query_intent` / `text_normalize` читают конфиг.
- R3/C3: `rediscover_fastagg_url()` в capabilities/discover (кандидаты host.docker.internal:11435…); без записи в rag.env. Авто-reprocess embedding уже в capabilities watcher.
- C4: UI подсказка Graph + System reprocess → Rebuild. `GRAPH_AUTO_REBUILD` default не меняли.
- docs/LESSONS.md создан (L-07/14/30/31). ROADMAP.md в репо отсутствует — статусы только здесь/CHANGELOG.
- Артефакты: `artifacts/20261204-040-step1/`.

## 2026-12-03 — G-fix E2E + pipe-buffer follow-up

- Setup `/SILENT` now always uses Install-Progress-Gui (not only interactive); ISCC path includes LocalAppData.
- Second hang: redirect stdout + failed BeginOutputReadLine → child blocked on pipe after GHCR miss; **no redirect**, log-tail only.
- E2E `artifacts/20261203-1547-gfix-setup/`: test2 `:28082` PASS (admin/admin, GUI exit 0); live `:28080` kept. GHCR `:0.3.1` unpublished → local tag from 0.3.0.

## 2026-12-03 — Zero-touch principle + admin/admin (v0.3.1)

- Principle (all later releases): after install/update user never edits files or runs commands.
- Admin: clean install → `admin`/`admin`; upgrade keeps `ADMIN_PASSWORD` from `config\rag.env` (0.3.0 generated passwords preserved). POSTGRES/SESSION still RNG + reuse.
- UI: nav «Профиль»; soft banner while default password; `/api/auth/me.using_default_password`.
- Remaining zero-touch (FASTAGG rediscover, State panel auto-fix, background migrations UX) — backlog after G-fix E2E.

## 2026-12-03 — G-fix Install-Progress-Gui hang (v0.3.1)

- Bug: `Start-StackJob` kept `$p`/`$timer` local; Tick `while (-not $p.StandardOutput.EndOfStream)` → after scope exit `$p=$null` → infinite UI loop; Setup `-Wait` never reached health/final UI (~428 null errors).
- Fix: `$script:proc`/`$script:timer`; progress = tail of Install-Stack `-LogPath`; drain stdout/stderr async; finish on `HasExited`; Retry/Close on failure.
- SelfTest: `Install-Progress-Gui.ps1 -SelfTest` + `scripts/windows/Test-Install-Progress-Gui.ps1` → `artifacts/20261203-gui-gfix/`.
- AppId unchanged. Real Setup.exe GUI E2E on `D:\RAG5060-test2` — follow-up after password slice.
- VERSION **0.3.1**.

## 2026-12-03 — L1l pre-v0.3.0 polish

- Artifacts `artifacts/20261203-0920-l1l/REPORT.md`.
- Secrets: RNG ADMIN/POSTGRES/SESSION; reuse on upgrade; `config\admin-password.txt` ACL; health/UI weak-default warn.
- Backups → `{Root}\backups\`; MIR only `app\`; uninstall keeps `backups\`.
- Clean `D:\RAG5060-test2` `:28082` / `rag5060test2`: FASTAGG `host.docker.internal:11435`, health ok, masked rag.env in report.
- `update.ps1` migrations FAIL → `Restore-RagPgDump` (function proven; full fake-migration updater not_run).
- Chat `model` = fastagg `llm_model_ref` (was stale `qwen3:8b`).
- VERSION `0.3.0`. No push/tag from agent — commands in REPORT. Ask before wiping test stacks (keep data).

## 2026-12-02 — L1k E2E install (real stack)

- Artifacts `artifacts/20261202-1530-l1k/REPORT.md` — slim payload allowlist; fail=5 root-caused; full install on `D:\RAG5060-test` `:28081` / `rag5060test` beside live `:28080`.
- Fixes: FASTAGG → `host.docker.internal`; silent upgrade keeps `/UIPORT`+`/COMPOSEPROJECT`; FORCE_FAIL_HEALTH stops stack → updater rollback; autostart via `runasoriginaluser`.
- Evidence: docker ps before/after, health, smoke-chat, inbox processed, UI System «Версия 0.3.1-dev» + rollback history. No push/tag. Ask before wiping test app (data keep).

## 2026-12-02 — L1j zero-touch online install/update

- Artifacts `artifacts/20261202-1515-l1j/REPORT.md` (Setup 0.3.0-dev, layout+uninstall PASS; full stack smoke not_run).
- `scripts/windows/*`: SystemCheck GUI, Ensure WSL/Docker, Open/Stop/Doctor/Autostart, Install-Stack + Progress GUI, UpdateWatch.
- `docker-compose.images.yml` (ghcr pull → build fallback); `packaging/release.json`; Inno shortcuts + desktop «RAG-5060»; silent upgrade flags.
- API/UI: `/api/admin/updates/check|apply|history`; System tab «Обновления».
- CI: GHCR images on tags; install-test layout-only (Docker E2E not on windows-latest).
- VERSION `0.3.0-dev`. No push/tag from agent.

## 2026-12-02 — L1i Setup.exe (Inno) + GitHub Releases

- Artifacts `artifacts/20261202-1321-l1i/` (`REPORT.md`, `fastagg-installer-notes.md`).
- `packaging/rag5060.iss` + `build-installer.ps1`; workflow `rag-windows-installer.yml`; `VERSION=0.2.0`.
- `update.ps1`; health `version`; catalog/prompt human titles (Чехов / Дама с собачкой).
- Tag `v0.2.0` triggers Release with Setup.exe + SHA256SUMS.

## 2026-12-02 — L1h Windows installer (root layout + inbox watcher)

- Artifacts `artifacts/20261202-1010-l1h/REPORT.md` (+ tree of `D:\RAG5060-test`).
- `New-RagRoot.ps1`, `install-root.ps1`, `RAG5060-Setup.cmd`, `move-data.ps1`, `uninstall.ps1`.
- Compose overlays: `bind.yml`, `external-db.yml`, `external-qdrant.yml`; start waits for fastagg.
- API `inbox_watcher` → processed/failed; admin exposes watcher state. Full second-stack smoke not_run (parallel compose).

## 2026-12-02 — L1g quality gate (placeholders, support, catalog, gold)

- Artifacts `artifacts/20261202-1225-l1g/` (`REPORT.md`, `matrix-10q-after.json`, `accuracy.json`).
- Policy `l1g-policy-v1`: scrub invalid `[n]`/OOR cites; truncate clip; blocking support/grounding; digit-anchor cross-lang; boilerplate demotion.
- Catalog: `chehov`↔Chekhov; cycle «Герой нашего времени»; honest miss for Мёртвые души / Дуэль.
- Gold matrix **10/10** on 1.5b via fastagg (UI `:28080`). No push.

## 2026-12-02 — L1f answer polish + fastagg embeddings + deploy path

- Artifacts `artifacts/20261202-1211-l1f/` (REPORT, smoke/matrix metrics, doctor zip).
- Anti-repeat + citation align (`l1f-policy-v1`); smoke/10q: dup=0, piles=0, avg cites≤2.
- FASTAGG_URL-first; embedding from aggregator; health `ollama_host=null` in core; index freshness.
- install: existing-detect + backup; `Wait-RagHealthy`; `doctor.sh`; volumes not wiped.

## 2026-12-01 — Ollama opt-in (не по умолчанию)

- Compose: `ollama` только в `profiles: ["ollama"]`; core без profiles; `api` без `depends_on: ollama`.
- Health/discovery: fastagg → ollama → none + hints; VRAM warning если оба; native Ollama roles из `/api/tags`.
- Scripts: default core; `-WithOllama` / `--with-ollama` (+ `-Force` при живом fastagg).
- Artifacts `artifacts/20261201-124305-ollama-optin/REPORT.md`. Том ollama не трогали.

## 2026-12-01 — L1e installer + DB work index

- Artifacts `artifacts/20261201-122326-l1e/` (`REPORT.md`, install/doctor/matrix).
- Hardcoded WORK/CHARACTER maps removed → `work_catalog.py` from DB; missing works refused honestly.
- Scripts: `install.ps1` / `start.ps1` / `update.ps1` / `doctor.ps1` / `install.sh`; smoke PASS; UI port 28080 on laptop.
- Volume recreate **not** done (compose warns bind mismatch — ask before wipe).
- 5060 Ti: fastagg modern health fields + CUDA runtimes for GPU embedder; import corpus via `-ImportCorpus`.

## 2026-11-30 — L1d matrix + report (quality FAIL vs 8/10)

- Artifacts `artifacts/20261130-101026-l1d/` (`REPORT.md`, `matrix.json`, `matrix-answers.md`).
- hybrid+4b **2/10** confirmed, 0 role leaks; hybrid+1.5b 3/10. Goal ≥8/10 **not met**.
- Chat-format + peel/prefill + multi-file work tokens + ending tail; embed limit from health (`n_ctx=8192` GPU).
- Corpus gap: no «Мёртвые души» in classic_. Force-sync API container required (stale chat.py).

## 2026-11-30 — L1d Step 4 embedder limits

- Truncate/chunk from capability `max_input_tokens|n_ctx|n_ubatch` ×0.95; no fastagg source changes.

## 2026-11-30 — L1d Step 3 work binding

- Work/character aliases → hard filename stem filter; ending boost; summarize even-sample + map_reduce.
- Dense retrieval client bug fixed. Author audit+normalize: preferred_author_key on chunks; live mismatches=0.

## 2026-11-30 — L1d Step 2 generation

- `generate_rag`: system+user chat via capabilities; leak/copy/continuation guards; labelled «не удалось сформулировать».

## 2026-11-30 — L1d Step 1 diagnosis

- Artifacts `artifacts/20261130-101026-l1d/DIAGNOSIS.md` + `diagnosis-inside-api.json`.
- RAG used `/api/chat` with a **single user blob**; finals often extractive paste → identical across LLMs.

## 2026-11-30 — L1d started

- Honest reclassify L1c-rerun answers as **FAIL** (source continuations, `user:` leaks, identical 4b/1.5b pastes). Infra (dense switch, no 503) kept.

## 2026-11-29 — L1c rerun (FAIL answers)

- Artifacts `artifacts/20261129-1755-l1c-rerun/`. Role synonyms + failed halt; embedder → hybrid → `chunks_bge_m3_Q8_0_1024` switch, `zero_ratio=0`, `chunks_v1` kept.
- Bootstrap: `qwen2.5-1.5b-instruct-q4_k_m.gguf`; LLM switch via dashboard https://127.0.0.1:47080.
- Matrix 0×5xx but **answers FAIL** (continuations / role leaks / same paste across models). Stop/start: RAG survives.
- Extrapolation 500 docs @~60 chunks: ~6–10 h CPU embed.

## 2026-11-29 — L1c report (FAIL)

- Artifacts `artifacts/20261129-1755-l1c/`. Bootstrap placed `bge-m3-Q8_0.gguf` and registered the role.
- Role never became available: node TLS cert is not valid for `192.168.1.16`. No reindex; `chunks_v1` kept.
- fastagg stop/start: RAG health and chat stayed HTTP 200. LLM cluster did not auto-load. Second model not on disk (see report for a 1.1 GB Qwen2.5-1.5B file).

## 2026-11-29 — L1c Step 2 (no 503 on compound questions)

- LLM calls are clamped to the probed token budget; HTTP 503 shrinks the prompt and retries.
- Compare questions are split per author, summarized, then synthesized.
- Theme labels drop the «Темы (содержание):» prefix.

## 2026-11-29 — L1c Step 1 (atomic embedding collection)

- Reprocess writes a new Qdrant collection and switches `qdrant_active_collection` only when a sample has zero_ratio=0. Previous collection is kept.

## 2026-11-29 — L1c Step 0 (model bootstrap)

- `configs/models.yaml` + `scripts/models/bootstrap.py`: pick a fitting GGUF, resume download, sha256, `POST /fastagg/roles`.
- `start.ps1` runs bootstrap before compose. Offline miss → lexical + `/api/capabilities` `missing[]`.
- fastagg source not modified.

## 2026-11-29 — L1b matrix + report (FAIL)

- Artifacts `artifacts/20261129-113813-l1b-model-agnostic/` — **FAIL** (criterion: no garbage in all configs).
- Matrix: lexical×qwen3-4b and qwen3:8b alias → **6/7** correct-work/no-garbage; compare-Q → **503**; embedder config **blocked**.
- Graph during reprocess: max overview 72 ms; no pre-reform theme labels; mock 3×16GB → heavier policy.
- Steps 0–5 landed in commits `b48b791`…`d61d717`; L1a-100 reclassified FAIL mechanics.

## 2026-11-29 — L1b Steps 6–7 (matrix + report)

- Artifacts `artifacts/20261129-113813-l1b-model-agnostic/` — **FAIL** (honest): 6/7 OK lexical×{4b,8b-alias}; compare Q → 503; embedder config blocked.
- Graph during reprocess: health/overview ≪1s; no pre-reform theme labels; mock 3×16GB → heavier policy.
- Remains 2e: enable embedding GGUF, fix compare prompt budget, denser grounding, optional FTS index migration.

## 2026-11-29 — L1b Step 5 (generation adapter + guards)

- `llm_adapter`: chat/messages vs generate from probe; think off; stops; 503 backoff; reasoning strip.
- `answer_guard`: fragment/copy/banner/URL checks; budget packing; extractive fallback when LLM fails.
- Citations show author/title labels; Cyrillic title→text stem fix for Latin filenames.
- Smoke: correct works for Печорин/Кавказский пленник/Капитанская дочка; answers still shallow on 4b without dense (not wrong-corpus).

## 2026-11-29 — L1b Step 4 (hybrid retrieval)

- `retrieval.py`: PG FTS (`simple`) + optional dense, RRF weights from policy; heuristic rerank; author+title filter keeps author on fallback.
- Chat uses hybrid_retrieve; vector weight 0 when embedder down.

## 2026-11-29 — L1b Step 3 (reprocess)

- `POST/GET /api/reprocess?scope=embeddings|normalize|analysis&where=…` (idempotent, progress).
- Live: embeddings → marked 103 versions `embedding_pending` (embedder off, **Qdrant not deleted**); normalize `prefix:classic_` 102/102.
- Auto-start embeddings reprocess when embedding role appears in capability watcher.

## 2026-11-29 — L1b Step 2 (index quality gates)

- Stop writing zero vectors: ingest → `embedding_pending` when embedder unavailable; quality fail → `failed`.
- `text_normalize` (markup/дореформа/homoglyph) + provenance in `Chunk.metadata_json`; `embed_quality` invariants.
- Smoke upload → status `embedding_pending` (not ready+zeros).

## 2026-11-29 — L1b Step 1 (capability probe)

- `probe.py` + `adapters.py`: LLM chat/generate, think flag, stops, effective_ctx, tok/s; embedding dim/norm/batch/semantic (soft-fail).
- Profile cached per model_ref; `/api/capabilities?probe=1` force refresh.
- Live: adapter `qwen-family`, ctx 4096, chat+generate true; embedding available=false with honest error.

## 2026-11-29 — L1b Step 0 (discovery + policy)

- L1a-100 переклассифицирован как **FAIL механики** (нулевые векторы / мусор не должны быть PASS).
- `apps/api/services/capabilities/`: discover из `FASTAGG_URL|OLLAMA_HOST` → `/api/health`, policy engine (пороги/формулы, не имена моделей), watcher, improve_queue.
- `GET /api/capabilities`; `/api/health` разделяет `llm` / `embeddings` + `degradation` (сейчас `embedding_unavailable` → lexical_only).
- UI pill «лексика/гибрид · strategy»; mock 3×16GB → heavier policy (unit).
- Live: policy `embedding_mode=none`, reasons logged; `POLICY_TESTS_OK` in api container.

## 2026-11-29 — L1a-100 Wikisource classic corpus

- Run `artifacts/20261129-104227-corpus-l1a-100/` — **FAIL механики** (ранее partial_pass): zero_ratio=1.0 + мусорные ответы.
- Corpus: 100 Wikisource TXT (Pushkin 30 / Lermontov 25 / Tolstoy 30 / others 15), ~6.47M chars; validate `ok_l1a`.
- Upload: 2×50 via API + WiM repair after nginx `client_max_body_size 40m` (`b4ef865`); prefix `classic_`.
- Index: 6150 chunks/points; **zero_ratio=1.0** (N1 stub embeddings).
- Chat: 4/5 OK; «Кавказского пленника» Толстого → fastagg generate **503** (alt phrasing 200, quality weak under N1).
- Graph rebuild `scope=all`+topics: **blocker_3e=false**, max probe 293 ms; themes=4, topics=16, classic works=100.
- Fetcher fixes: `87125e3` `b111559` `a31a7a7` `295fac3`.

## 2026-11-28 — laptop port hygiene (start/stop)

- `scripts/win-ports.ps1`: reserved 11435/47080/18080–18082/…; UI prefer **28080+**; map listeners.
- `start.ps1` reuse healthy nginx, no duplicate stack; `stop.ps1 -AlsoFastagg` / `stop-fastagg.ps1` closes coordinator+llama; `start-fastagg.ps1` no duplicate ( `-ForceRestart` ).
- `.rag-ui-port` в `.gitignore`.

## 2026-11-28 — laptop L0 (Docker Desktop) partial

- Run `artifacts/20261128-185900-laptop-l0/` — **partial** (не full PASS).
- UI **:28080** (18080 занят fastagg `llama-server` engine_port).
- LLM fastagg `qwen3-4b-Q4_K_M.gguf`, **effective_ctx=4096**; embedding/rerank roles без model_path → не используем; CPU path `BAAI/bge-m3` / collection `chunks_v1` dim 1024.
- Fixes: `7d1593e` ready/psycopg+llm_backend; `8cba637` Qdrant uuid5 point ids.
- Sample upload+chat with citation **PASS**; real nonzero BGE-M3 vectors **FAIL** (N1 / нет torch в образе).
- Start: `.\start.bat` (Windows Docker Desktop; не Ubuntu WSL).

## 2026-11-28 — laptop L1 prep: document-graph + classic corpus

- Branch `feature/document-graph`; overlay fastagg + start/stop scripts restored.
- Корпус `D:\RAG5060\inbox\classic_ru`: **5367** TXT (`classic_*`) из Russian-Ebooks; обязательные авторы: Tolstoy **1292**, Gogol **199**, Pushkin **689**, Lermontov **160** (+ Chekhov/Dostoevsky/Gorky/Turgenev).
- L0 разблокировал LLM; L1 corpus upload ещё не гонялся целиком.

## 2026-11-12 — Graph pinned selection (Obsidian selected note)

- Click (&lt;3px) pins highlight + side panel; leave cursor keeps selection; hover overlays then restores
- Esc / empty click clears; Shift+click multi; `?sel=` in hash; double-click → local
- Report screenshot `artifacts/20261112-graph-s3b/screenshots/07-selection-pinned-cursor-away.png`

## 2026-11-12 — Slice 3b (Obsidian Graph polish, sigma 3)

- Preflight: 2d overview labels + `kind=unthemed` («Без темы») OK
- Step 0: sigma **3.0.2** UMD + slim d3-force stack (full d3.min.js dropped from SPA)
- Step 1: arrow edges, hover reducers, theme-aware label plates, live ◐ `setSetting`
- Steps 2–4: Obsidian sizes/palette/top-k, layout pull+clusters, **node drag**, settings toggles/↺
- Step 5: perf 1500/5000 ≈60 FPS; 3000 hover 37 → hideEdgesOnMove ≥1200
- Report `artifacts/20261112-graph-s3b/`; knowledge **S62/A27**; ROADMAP **F15.6d**
- Note: UI ↻ rebuild can block API worker — restart api if health hangs

## 2026-11-12 — Slice 2d (homoglyph / inter / unthemed / labels)

- Homoglyph Latin→Cyrillic in `clean_chunk` + tokenize; INDEX_VERSION **17**; en untouched
- Inter-theme: unified cut/min(vol); grid picks theme_resolution **1.3** (max_inter≈0.20, purity 0.42)
- Proper: play-speaker mid-cap + patronymic/cross-work; common nouns kept
- «Без темы»: top-level `kind=unthemed`; not a vote target; low-conf keeps secondary
- Labels: stem-grounded, reject «A и B», theme≠topic, 3-term fallback without work title
- α=0.6 / same_author_factor=0.35 / vec cache rev `2d-2` unchanged otherwise
- Report `artifacts/20261112-075149-topics/` **PASS** (groups 3/3, noop 23ms, wo_llm≈2.2s)
- Knowledge: **S61**, **A26**, E-topics-inter-metric / homoglyph; ROADMAP **F04.18i**

## 2026-11-12 — Slice 3 (Obsidian Graph UI)

- Vendor: graphology 0.25.4 + sigma 2.4.0 + d3 7.9 (offline under `apps/web/vendor/`); adapter `js/graph/graph-view.js`
- Shell: levels overview/theme/topic/local, hash crumbs, settings parity, Obsidian look (`#1e1e1e` / `#7f6df2`), position cache, rebuild/stale
- Smoke: overview 31/217 in 37 ms, 61 FPS; theme 97/730; local 122/941; **0 external** Network
- Fix: sigma `nodeKind` not `type` (E-20261112-sigma-node-type); API image rebuilt for level routes
- Knowledge: **S60**, **A25**; ROADMAP **F15.6c**; report `artifacts/20261112-graph-s3/`

## 2026-11-12 — Slice 2c (proper nouns, weak texts, grounded labels, cache)

- Proper/dialogue cap + entity person/place ban; weak/short → «Без темы» (unthemed≤10%); theme_resolution 1.3; grounded LLM labels; vec_cache + stage_ms
- α=0.6 / same_author_factor=0.35 unchanged
- Report `artifacts/20261112-064335-topics/` **PASS** (purity 0.36, groups 3/3, recluster 3.2s, overlap 1.0)
- Knowledge: **S59**, **A24**, E-topics-proper / labels-slow; ROADMAP **F04.18h**; mirrors `Обучение/docs/*`

## 2026-11-11 — Slice 2b (thematic vectors, not author folders)

- Report: `artifacts/20261112-052018-topics/`
- `topic_vectors`: author-entropy ≥0.5 & ≥3 authors, style stops + auto-style, ru gerunds, noun boost, leave-one-out debias α=0.6, term_cap/top_k for speed
- Cluster graph: `topic_knn` (k=10, cross-author quota), `same_author_factor` **0.35**; `work_lex_similar` weight 0 (viz only)
- Quality: lex_same_author_share **0.3458** (was 0.978); theme mean purity **0.3682** (≤0.75); 100% pure themes **0**; expectations **3/3**
- Labels: thematic c-TF-IDF + Ollama `qwen3:8b` (fallback terms); secondary_topics in API
- Perf: noop **14ms**; recluster id overlap **1.0**; full w/ LLM ~144s (cluster-only ~70s); incremental **21ms** after graph reuse
- Config: `configs/graph_topics_expectations.json`, `topic_style_stopwords` in lexicon; pytest topic unit **22 passed**
- No α-grid needed (purity already ≤0.75 at α=0.6 / factor=0.35)
- Knowledge: **S58**, **A23**, E-20261112-topics-author-folder / report-hang; ROADMAP **F04.18f/g**, **F15.6b**; mirrors `Обучение/docs/*` + RESULTS

## 2026-11-11 — Slice 2 steps 1–7 (themes/topics)

- INDEX_VERSION stays **16** (collection is an alias of `in_theme`; no index rebuild)
- `same_author_factor` **0.6**; lex 0.45 / refers 1.9 / shared_entity 1.8; topic_resolution 2.6; theme_resolution 1.0
- Report `artifacts/20261111-104731-topics/`: works **371**, topics **19**, themes **4**, «Без темы» **6** (1.6%)
- Author purity: content topics 17, 100% pure **8** (share **0.4706**), mean 0.9095, half-rule **pass**
- Stability: hold out 25% (92 works) keeps the remaining works' topic ids at **100%**; +5 works stay incremental
- Topics build **11.1s** after a warm index (noop load 3.0s); `pytest tests/unit/test_graph_topics*.py` **17 passed**
- S57/A22. API: `GET /api/graph/overview?view=levels`, `/themes/{id}`, `/topics/{id}`, `/local/{id}`, `/search`, `/nodes/{id}`; non-UUID `/edges/{id}`; `POST /rebuild?scope=index|topics|all`
- Labels are mixed. War, poetry, and faith read as themes («адъютант, пехотных — Набег»; «хладный, забвенье, вдохновенье»; «учения, религиозного — Царство Божие»). The Chekhov theme is still an author folder (purity 1.0, speech «нешто, тово»). The large multi-author prose theme is labeled with style words («дескать»), not a subject.

## 2026-11-11 — Slice 2 step 0 (1e leftovers)

- INDEX_VERSION=**16**; report `artifacts/20261111-101906-graph-index/`
- refers_to estimated_precision **90%** (n=29 auto-judged); person titles quoted-only; Melitel/competing-name rules
- shared_entity: work-level df, cross-author ≥2 strong; «Иван Федорович» alone no cross-author edge
- fr/de → `other` (not en-lex); mixed Latin islands gated; en lex no longer flooded with French
- stage directions stripped structurally; top-30 lex terms clean of целует/уходят/…
- perf: warm full **74s**, noop **48ms**, +10 **3.5s**; healed corpus `fingerprint` shadow bug
- overrides_applied **33**; isolated_works **5**; pytest graph unit **93 passed**
- Next: steps 1–7 topics/themes + level API

## 2026-11-11 — Graph 1e-M multilang (ru+en)

- INDEX_VERSION=14; S56/A21; F04.18e
- `graph_lang.py`: language/doc_kind, EN stem, identifiers (RFC/ISO/TLS/code), literary gate
- Lexicon nested `{ru,en,shared}`; per-lang IDF/lex (no cross-lang lex; note → local Ollama later)
- `shared_entity` cross_lang for language-agnostic ids; technical `edition_of` + tech refers
- Tests: `test_graph_multilang.py` 8 + full graph unit **84 passed**; fixtures `tests/fixtures/graph_multilang/`
- Report: `artifacts/20261111-072215-graph-index/` — lang `{ru:690,mixed:10,en:2}`, doc_kind fiction-heavy; cross_lang=0 on classic (EN only in fixtures); isolated_works **1.3%**; good/bad green
- Artifact cache now keyed by `index_version` (invalidate on extractor changes)

## 2026-11-11 — Graph 1e acceptance report

- Report: `artifacts/20261111-062930-graph-index/` vs `20261111-050958` (INDEX_VERSION=11)
- isolated_works_no_cocited: **5 / 386 (1.3%)** (was 105 / 38%); weak 5/2814
- regression good: **all found**; bad: **all absent**
- duplicates 28 + contained_in 97; Anna frag=165 one work_key; co_cited accepted=0
- built_ms full≈139s (**over** ≤70s target); noop≈1.9s (**pass** ≤2s)
- pytest graph unit: **76 passed**
- refers_to sample n=40 in report (manual ≥90% — fill ok?); overrides stub 33 no-author

## 2026-11-11 — Graph 1e lex recall + dup speed

- Dual signatures (tf·idf ∪ residual), same-author soft kNN, cross-theme stems from lexicon
- Isolation metrics on canonical docs only; faster blake2b/int shingles + minhash
- Regression good (Gandhi / безумие / Воскресение↔Карамазовы) green; bad clean
- INDEX_VERSION=11; pytest graph unit 76 passed

## 2026-11-11 — Graph 1e report status

- Report: `artifacts/20261111-055631-graph-index/` vs `20261111-050958`
- duplicates 28 + contained_in 97 (contains=99); co_cited filtered (accepted=0)
- isolated_works_no_cocited share=0.38 (target ≤0.10) — **failed**; weak_edges 2/183 OK
- regression good: Gandhi / О безумии still absent; bad clean
- built_ms≈504s (**failed** ≤70s) — shingle hashing cost; noop unit OK
- pytest graph unit: 76 passed

## 2026-11-11 — Graph 1e E1 fix (shingle hashes)

- Full shingle hashes (n=5); compare to top-8 longest per work; eb→duplicate, fragments→contained_in
- Report `artifacts/20261111-054754-graph-index/` (pre-fix); re-report pending
- weak_floor default 0.12; unit duplicates green

## 2026-11-11 — Graph 1e E3–E8

- E3 co_cited: drop >N / alphabetical / list-query; weight×0.5; isolated_*_no_cocited
- E4 shared_entity: strong only df≤3; exclude author FIO/title; cross-author ≥2 strong
- E5 work_mentions_author weight fix; ambiguous Gorky needs name/initials
- E6 refers: question/person titles quoted-only; ambiguous/foreign → confidence=low ×0.3
- E7 configs/graph_overrides.json; E8 noop rebuild when fp+params unchanged
- pytest graph unit: 76 passed

## 2026-11-11 — Graph 1e E2 (work-level lex)

- Work vectors: 1+log tf, IDF, df∈[2,30%], burstiness, mutual kNN, weak floor
- style_burst_hints + speech/stage excluded; INDEX_VERSION=10
- Tests: theme link, burstiness, weak floor

## 2026-11-11 — Graph 1e E1 (duplicates + contained_in)

- task_id: T-GRAPH-IDX-1E — in progress (E1 done)
- Minhash-128 / LSH; duplicate Jaccard≥0.8; contained_in coverage≥0.8; contains edges
- DF only on canonical; refers_to container→nested → contains; INDEX_VERSION=10
- Tests: Anna canonical/duplicate/contained; story-in-collection contains

# Progress

## 2026-11-11 — Lifecycle clarifications (F04.18c)

- params_hash includes `graph_lexicon.json` SHA1; atomic index + `current/<tenant>.json` (fail keeps previous)
- File lock `graph/locks/<tenant>.lock` + dead/timeout clear; stale after ingestion; `GRAPH_AUTO_REBUILD` (default false)
- Test 6 edition/volume + tenant isolation; CONNECTIVITY_LIFECYCLE.md updated; pytest graph unit 64 passed

## 2026-11-11 — Knowledge sync after 1d (S48/S51)

- S55 + A20; ERRORS E-20261111-{refers-partial-lower,lex-proper-names,report-dataroot}
- ROADMAP F04.18a/b + F15.6a checked; mirrors `Обучение/docs/*` synced

## 2026-11-11 — Graph connectivity 1d complete (report)

- task_id: T-GRAPH-IDX-1D-A — verified (unit + corpus report)
- Report: `artifacts/20261111-050958-graph-index/` vs baseline `20261110-133444` (v3)
- INDEX_VERSION=9; refers 640→51; shared 673→328; lex 664→449; no_author 48→33 (text_header=15)
- refers precision sample ≈90%; built_ms warm≈62s (cached=702); cold full≈98s
- Lifecycle Part B already in 7f0937d; unit lifecycle 6 passed; CONNECTIVITY_LIFECYCLE.md present
- Gandhi: absent on full corpus due to high-df shared stems after name drop (pair-only score≈0.60)

## 2026-11-10 — Graph connectivity 1d A6–A7 (duplicates + isolation report)

- task_id: T-GRAPH-IDX-1D-A — in progress (A1–A7 done)
- Shingle near-dupes within work_key → canonical / duplicate_of; df/stats from canonical only
- isolated_content vs isolated_structural + top-20 reasons; author degree separate from works
- Report: build_mode/lifecycle, refers sample×40, no-author preview; INDEX_VERSION=8
- Tests: 58 passed
- Next: full corpus report vs 133444 + lifecycle verify

## 2026-11-10 — Graph connectivity 1d A4–A5 (authors + text_header)

- task_id: T-GRAPH-IDX-1D-A — in progress (A1–A5 done)
- `graph_authors.py`: capitalized-only mentions; reject hyphen compounds / wrong given names / wrong initials; confidence high|medium; commentary zone ×0.3
- text_header: FIO in first ~10 lines → author_source=text_header (Herzen case)
- author_name_table surnames/initials in `configs/graph_lexicon.json`; INDEX_VERSION=7
- Tests: 43 passed
- Next: A6 duplicates + A7 report

## 2026-11-10 — Graph connectivity 1d A2–A3 (lex names + entity strength)

- task_id: T-GRAPH-IDX-1D-A — in progress (A1–A3 done)
- Lex: name forms from mid-cap ≥0.7 before stemming; diminutive/editorial/speech dropped; ≥3 shared; single-term >50% rejected
- Entities: lemma group (Анна/Анной); strong/weak/drop; ≥1 strong required; interjections/pronouns dropped
- Regression list: bad += Слабое сердце/Обручение Даши ↔ Отцы и дети; Мёртвые души → same_work check
- Tests: 36 passed; INDEX_VERSION=6
- Next: A4 mentions zones + A5 text_header

## 2026-11-10 — Graph connectivity 1d A1 (strict refers_to)

- task_id: T-GRAPH-IDX-1D-A — in progress (A1 done)
- `apps/api/services/graph_refers.py`: full-title token match; no lowercase; genre 0–2 tokens before; exact quote=title; one-word only quoted|genre; same-author / frequent titles need strong form; zone commentary ×0.3
- `layer_b_refers_to` wired to grefer; `multiword` from full title tokens; INDEX_VERSION=5
- Tests: `test_graph_refers.py` + graph_index — 29 passed
- Next: A2 lex names + A3 entities

## 2026-11-10 — Graph connectivity lifecycle (1d)

- task_id: T-GRAPH-IDX-1D — verified (unit)
- Spec: `docs/graph/CONNECTIVITY_LIFECYCLE.md`; S54; A19
- `configs/graph_lexicon.json` — language-only editable rules (offline)
- Per-doc artifacts under `graph/doc_cache/<tenant>/`; index key `tenant+fp+v+params_hash`
- `build_mode` full|incremental; lifecycle counts; background `schedule_rebuild` single-flight
- `POST /api/graph/index/rebuild` async by default (`sync=true` for tests); stats → building|ok|missing
- `reset-rag` invalidates indexes + doc caches
- Tests: `test_graph_index_lifecycle.py` + suite — 32 passed; INDEX_VERSION=4

## 2026-11-10 — Graph connectivity index slice 1c (complete)

- task_id: T-GRAPH-IDX-1C
- Text clean + mentions_author + strong refers + entity sentence-start + lex sans names + work merge/agg
- Report: `artifacts/20261110-133444-graph-index/graph_index_report.md`
- Metrics vs 1b (`20261110-123456`): refers 2602→640; shared 2268→673; lex 1487→664; works 416→406; no-author 54→48; built_ms 319570→45430
- Layer ms: scan_clean~15s, refers~25s, lex~3s, mentions~1.7s (bottleneck=refers phrase scan)
- Work merge: Анна Каренина eb+ch+фрагменты; Братья Карамазовы части; Война и мир тома; Мёртвые души тома
- lex regression: good 4/6 found (Мёртвые души merged=same work; Gandhi pair absent); bad 4/4 absent
- Tests: 26 passed; INDEX_VERSION=3

## 2026-11-10 — Graph connectivity index slice 1c step 2 (mentions_author + refers)

- task_id: T-GRAPH-IDX-1C
- `mentions_author`: capitalized/initialed author forms → `author:<key>`; self-mentions skipped; no refers_to on works via surname
- `refers_to`: titles only; one-word/common/inflected hits need strong form (quoted|capitalized|genre_marker|near_author); `match_form` in provenance
- Build path cleans chunks via `clean_chunk_for_graph` before all textual layers; INDEX_VERSION=3
- Work aggregation: `log1p(sum)/sqrt(frag_a*frag_b)` + top-k; `work_mentions_author`
- Tests: 23 passed (graph_index + graph_text_clean)

## 2026-11-10 — Graph connectivity index slice 1c step 1 (text clean)

- task_id: T-GRAPH-IDX-1C
- `apps/api/services/graph_text_clean.py`: `clean_chunk_for_graph` strips real corpus banners (`Автор/папка`+`Файл`, `Автор`+`Название/часть`, fetch-ru-corpus `Произведение/Источник/Фрагмент`) and early-chunk edition/title lines; returns `header_info` (author/title/file)
- Ingestion does not inject these labels — they live in source `.txt`; cleaner parses observed formats, not guessed regexes
- Tests: `tests/unit/test_graph_text_clean.py` — 6 passed
- Next: mentions_author + strong-form refers_to

## 2026-11-10 — Graph connectivity index slice 1b (cleanup)

- task_id: T-GRAPH-IDX-1B
- Filename parse: source tokens `ch`/`eb`, strip `Russian`/author from title, `fragment_no`, `work_key`, `part_of`
- refers_to: multiword/rare-proper only, weight≥2 or multiword, hub filter, no same-work
- shared_entity: edition stop, case bias, stem fold, work-level df cap
- lex_similar: fixed RU (stem+cosine+work df); prior bug = tiny TF-IDF product threshold on fragment df
- co_cited: live vs `*-smoke`/`ping` eval sessions; quality_loop does not persist messages
- Tests: 17 passed; report script expanded
- New report: `artifacts/20261110-123456-graph-index/graph_index_report.md`
- Metrics: refers_to 15578→2602; lex_similar 1→1487; works=416; isolated_docs=19 (2.7%); isolated_works=10

## 2026-11-10 — Graph connectivity index (slice 1) step 4

- task_id: T-GRAPH-IDX-04
- API: `POST/GET /api/graph/index/*` on existing graph router (tenant from session)
- `scripts/graph_index_report.py` → `artifacts/20261110-120700-graph-index/graph_index_report.md`
- Real corpus: 702 docs / 12041 chunks / ~21.6k edges; refers_to noisy (short titles); lex_similar≈1 (raise recall next)
- Unit tests: 18 passed

## 2026-11-10 — Graph connectivity index (slice 1) steps 2–3

- task_id: T-GRAPH-IDX-02 / T-GRAPH-IDX-03
- `apps/api/services/graph_index.py`: layers A (theme/author), B refers_to, C shared_entity, D lex_similar, E co_cited + JSON cache helpers
- Unit tests `tests/unit/test_graph_index.py` — 12 passed (no DB, no Qdrant)

## 2026-11-10 — Graph connectivity index (slice 1) step 1

- task_id: T-GRAPH-IDX-01
- Extracted `_norm_ru` / `_STOP` / `_ENTITY_DENY` / entity extractors → `apps/api/services/text_entities.py`
- `chat.py` imports shared helpers (behaviour unchanged); `tokenize()` for lexical layer
- Tests: `tests/unit/test_text_entities.py` + health — 6 passed

## 2026-11-10 — Graph Obsidian-like UX (Cytoscape, no D3)

- Verdict: keep Cytoscape; D3 rewrite not needed
- UX: degree-sized nodes, prefix colors, hide orphans, BFS chain highlight (depth 1–3), click→local focus, CTA «Анализ» when sparse edges
- Files: `apps/web/graph.js`, `index.html`, `styles.css`; skill S53

## 2026-11-10 — F5 refused: Windows proxy on :18080

- Root: F5 не ломает сайт; Windows↔WSL publish на :18080 сам мигает (WSL curl ок)
- Fix: nginx publish `:28080`; `RAG5060.exe` reverse-proxy слушает нативный `:18080` → WSL:28080
- Verify: 12× health 200 через proxy; UI открыт `http://127.0.0.1:18080/` — окно exe не закрывать
- ERRORS E-20261110-f5-wslrelay-flap; compose `RAG_DOCKER_UI_PORT`

## 2026-11-10 — Knowledge contract: apply + replay

- Усилен смысл `docs/{SKILLS,ERRORS,ABILITIES}` (+ зеркала `Обучение/docs/`): у каждой записи алгоритм применения/повтора
- SKILLS: колонка «Как применить» + S51 + индекс по темам
- ABILITIES: «Как применить» + Replay + Skills; запрет yes/pass без replay
- ERRORS: id / reproduce / replay / prevent / links; `fixed` только с replay
- AGENTS.md: секция «Контракт знаний (S51)»

## 2026-11-10 — Chat send harden + graph visual polish

- Live smoke: chat=200, graph nodes/status=200 (`SMOKE_CHAT_GRAPH_OK`) while stack healthy
- Chat UX: preflight health + one retry + «Думаю…»; message clarifies local API (no internet)
- Graph: animated cose/breadthfirst, hover neighborhood dim, select pulse, canvas ambient gradient
- Skills S49–S50, ability A17

## 2026-11-10 — Docs sync + offline chat clarification

- User: offline-only; error only on chat «Отправить»; server was stopped
- Clarified in SKILLS S46–S48, ABILITIES A16, ERRORS 2026-11-10, ROADMAP F12.9–F12.10 + R11: Failed to fetch ≠ internet; need running local stack; WSL memory 12GB
- Ritual reminder: always read/update both `docs/` and `Обучение/docs/` + roadmap/progress

## 2026-11-09 — Site up / API unreachable (stale wslrelay)

- Symptom: graph UI visible, toast «нет связи с API»; green «offline» pill was misleading (CDN-free, not link status)
- Fix: WSL `networkingMode=mirrored`; revive script; launcher WSL-IP fallback; UI `API ок/нет` pill + clearer error text

## 2026-11-09 — Login root-cause fix (stack overflow + WSL port)

- Root: Graph `window.api = () => api()` recursion killed every browser login (`Maximum call stack size exceeded`)
- Also: WSL publish `127.0.0.1:18080` unreachable from Windows after flap; launcher `--force-recreate nginx`; API/DB race
- Fix: `ragApi` export; open port bind; no force-recreate; `_wait_for_db`; login retries; browser verified (chat UI after Войти)
- Skills S41–S43, abilities A14–A15, ERRORS entry

## 2026-11-09 — Login reliability + UI port 18080

- Host UI: `http://127.0.0.1:18080` (`RAG_UI_PORT`); launcher strict 3× JSON health; login never silent (`aria-disabled`, toasts, health poll)
- Faster API boot: ollama `service_started` only; skip bcrypt rehash every restart
- Verify: `scripts/verify-login-e2e.sh` → LOGIN_E2E_OK; skills S37–S40, abilities A14, ERRORS login/port entries; ROADMAP F12.5–F12.7

## 2026-11-09 — Document Graph Explorer (P0 MVP)

- Branch `feature/document-graph`: audit/ADR in `docs/graph/`, Alembic `20261109_0003`, `/api/graph/*`, Cytoscape vendor, SPA tab «Граф связей» (`/?tab=graph`)
- Detectors: SAME_FAMILY / EXPLICIT_REFERENCE / lexical SEMANTIC_SIMILAR (`token_jaccard_v1`); LLM OFF
- Smoke: sample.txt↔sample-b.txt edge+evidence; double rebuild idempotent (`edges_stored=1`); chat OK; pytest `tests/graph` 7 passed
- Gap: Qdrant still zero-vectors → `DEGRADED_NO_VECTOR_SEARCH`; no access_groups tables (tenant ACL as documents)

## 2026-11-06 — plan gap-fill (Admin UI Launcher)

Closed remaining items from `.cursor/plans/admin_ui_launcher_1e36b3e7.plan.md`:
- System panel + `/api/admin/logs` (safe job tail), compose/offline/hints on `/api/admin/system`
- Storage tombstone cleanup in UI
- Model Hub: URL progress, size limit, optional sha256, cancel job
- Launcher preflight disk/GPU + `RAG_DATA_ROOT`; `scripts/export-offline-images.sh`
- ROADMAP F11–F13 checkboxes marked done (static SPA accepted; React optional)

**Verify** (`artifacts/20261106-082053-post-plan`) — **passed** (`FAIL=0`)
- rebuilt `api` image; stack healthy on `:8080`
- admin system/logs/storage/dispatcher; activate `qwen3:8b` smoke OK
- UI System panel + tombstone/sha fields present
- S2: upload → ready → chat «12500 / НДС 20%» + citations

## 2026-11-06 — F14 Corpus Quality Loop

## 2026-11-06 — Query intent (произвольные RU-запросы)

- `apps/api/services/query_intent.py` + routing в `chat.py`: catalog / author_overview / summarize / extractive|cloze
- Smoke: «сколько Чехова…» → catalog, 77 названий; AGENTS.md секция «Chat: произвольные RU-запросы»
- Канон: S33–S34, A12; зеркала `Обучение/docs/*`

## 2026-12-12 — 0.4.2-part6 (catalog / overview / guard)

HEAD **`8cd0db6`**. Tag `pre042p6`→`ff3c450`. Fixes: `extract_quoted_title` no longer eats inventory tails; deterministic catalog (author/corpus/homonym/genre); multi-quote overview soft-pin; attribute evidence gate (color/phone); support_after false-refusal soften. Pytest **312**. Stand: flood of zero-vector `classic_ru_*` tombstoned (no reset-rag); restoring 134 em-dash docs + eval `eval_out_p6`. Отчёт `artifacts/classic_ru_100/SUMMARY_CLASSIC_RU_100_P6.md`. Push нет.

## 2026-12-12 — 0.4.2-part5 (classic-ru-100 general fixes)

HEAD **`47d0b00`** (`dc6112a`+label echo+SUMMARY+auto-improve guard). Oblique-case `work_index` + no `missing_work` short-circuit; em-dash `_parse_filename` + catalog stem match; soft `work_pin` boost; label prompt-echo filter; `retrieval_filename_prefix` default `""`; auto-improve recipes **не** сбрасывают `chat_prompt_mode` в extractive. Pytest **301+**. Index 134/7203/`chunks_v1`/zero_active=0; prefix `""` + mode `general` после restart. Eval → `artifacts/classic_ru_100/eval_out_p5/`: source_hit@5 **0.6→0.8**, ret_n=0 **33→3**, false_refusal **0.825→0.7**, refusal_acc neg 0.9, parametric 1.0, extractive_on_neg **0**. Отчёт `docs/SUMMARY_CLASSIC_RU_100_P5.md`. Откат `pre042p5`. Push нет.

## 2026-12-12 — 0.4.2-part4 (extractive neg + sibling disambiguation)

HEAD **`0c22e07`** (`9ebae23`+attribute). Extractive on neg **0**; refusal_acc neg **1.0**; source_hit@5 **0.786→0.833**; misses 18→14. Pytest **288**. Отчёт `docs/SUMMARY_042_PART4.md`; eval `artifacts/042_full102_p4/graph_off/`. Откат `pre042p4`. Push нет.

## 2026-12-11 — 0.4.2-part3 (retrieval diagnostics + fact misses)

Диагностика 34 misses: pack-as-author / catalog short-circuit / loose work-pin. Stage fields в `quality.retrieval`; общие фиксы intent+RRF/title/diversify. Pytest **278**. Отчёты `042_retrieval_diag.md`, `SUMMARY_042_RETRIEVAL.md`; eval `artifacts/042_full102_p3/graph_off/`. Push нет.

## 2026-12-11 — 0.4.2-part2-fix (extractive gate)

HEAD **`a641eac`**: ужесточён `honest_extractive` (anchors + stem cover). Q098 → not_found; extractive on neg **0**; refusal_acc neg **0.75**. Отчёт `reports/SUMMARY_042_P2_FIX.md`, артефакты `artifacts/042p2_fix/`. Откат образа `pre042p2_fix`.

## 2026-12-11 — 0.4.2-part2 (laptop AUTORUN)

Ветка `0.4.2-quality-laptop` @ **`0934ee1`**. Отчёты: `reports/042p2_step0..4.md`, `SUMMARY_042_PART2.md`; артефакты `artifacts/042p2_laptop/`.

- selfcheck_no_cover 6→**0**; judge live 4/4×3; pytest 263×2 без KI.
- 30q three-way: latency 20.1→8.5 с; **блокер:** refusal_acc neg 0.75→0.625, extractive на Q098.
- Стенд `:28080` rebuild; откат `pre042p2` / `pre042`. Push/tag нет.

## earlier — quality loop

Implemented offline quality loop + doc search + incremental reload:
- `/api/documents?q=` + corpus counts; Storage corpus metrics
- `/api/admin/quality/*` (level, runs, eval import/synth, auto-improve)
- fingerprint stale on upload/import; quality on full corpus (prefix cleared during eval)
- Admin tab «Качество»; ROADMAP F14

**Verify** (`artifacts/20261106-111729-quality`) — API/UI smoke **FAIL=0** (doc search, A→B reload, level offline).  
**Score fix** (`artifacts/20261106-112220-quality-fix`) — quality run **ok / strong / score=1.0** after clearing pack prefix during eval.

## 2026-11-03 — S1b → S2 → S3 verified

**S1b** (`artifacts/20261103-101124-s1b`) — verified
- Admin `/api/admin/system` + `/storage`; UI static `/` `/app.js` `/styles.css`
- Model Hub: `qwen3:8b` activated (smoke `OK`); launcher binaries + `status`
- Stack healthy on `127.0.0.1:8080`

**S2** (`artifacts/20261103-101308-s2`) — verified
- login → upload `sample.txt` → job `ready` → chat with citation
- Answer: invoice 12500 RUB / VAT 20% `[1]`; storage originals present

**S3** (`artifacts/20261103-102457-s3`) — verified (MVP slice)
- Tombstone delete + 404; deleted doc not listed; unknown UUID 404
- `POST /api/jobs/{id}/retry` (attempts++)
- API container restart + health restore
- `scripts/backup-mvp.sh` → `D:\RAG5060\backups\<stamp>\` (pg dump + ragdata + manifest)
- Retrieval stopwords → negative question `not_found`

**Constraint**
- C: ≥50 GB; heavy data on D: / WSL VHDX; `OLLAMA_NO_CLOUD=1`



