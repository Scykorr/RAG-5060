# ROADMAP (local RAG 0.4.0)

Статус: **0.4.0 в работе, не выпущено**. Источник решений: `ROADMAP_local_RAG_RTX5060Ti_16GB.md` + прогон `_prompts_0.4.0_fix`.

## Обязательные условия выпуска (R1–R4)

| ID | Условие | Статус |
| --- | --- | --- |
| R1 | Пароль админа при апгрейде сохраняется (БД = SoT) | **done** (test3 + live recreate) |
| R2 | Обновление из программы (локальный feed E2E) | **partial** — local feed check + SHA gate; full apply 0.3→0.4 still open |
| R3 | Rediscovery fastagg без правки rag.env | done (прошлый прогон) |
| R4 | Zero-touch (без ручных команд после Setup) | done / regression watch |

## Беклог 0.4.0 (fix)

| ID | Тема | Статус |
| --- | --- | --- |
| Q-metric | Рабочая метрика качества + валидация | done (fix step 1) |
| Eval E2E | Идемпотентный synth, dedupe, add/replace/delete | done (fix step 1) |
| A/B | Baseline vs final, graph on/off | done (fix step 1; fact sample) |
| Q6-LLM | LLM rewrite + heuristic fallback + mode switch | done (fix step 2; chat mode + direct LLM) |
| pytest | `tests/unit` в dev venv | **partial** — per-file run; 3 TIMEOUT (auth/health/topics_api), несколько FAIL |
| Live Anton | Восстановить вход + re-upgrade | open → fix step 3 |
| Setup UX | Папка установки, embeddings status, rebuild Setup | open → fix step 3 |

## Q1–Q10 / F1 / F3 (доказательства)

Сырые файлы: `artifacts/20261204-040-fix-step2/q*.json` (+ step1 graph/quality).

| Пункт | Статус evidence |
| --- | --- |
| Q1 сущности | `q1-nodes.json` |
| Q2 Leiden/levels | `q2-system.json`, `q2-levels.json` |
| Q3 provenance | `q3-edges.json` / `q3-evidence.json` (edges list path thin — follow-up) |
| Q4 инкремент | прошлые step4 артефакты + код `GRAPH_AUTO_REBUILD` |
| Q5 BM25 | код `LEXICAL_RANKER` + A/B step1 |
| Q6 rewrite | `q6-rewrite-compare.json`, `q6-llm-direct.json` |
| Q7 expand | chat `quality.retrieval.expand` в q8/q10 |
| Q8 graph assist | `q8-overview.json` + step1 `graph-guard-chat-link.json` |
| Q9 self-check / OOD | `q9-ood.json` |
| Q10 живой RU | `q10-fact.json`, `q10-list.json` |
| F1 источники | step5 + chunk API |
| F3 память | rewrite meta `history_turns` / compress flag |

## §3.13 Беклог 0.4.1 (качество)

| ID | Тема | Статус | Артефакт |
| --- | --- | --- | --- |
| EMB-01 | Полный reprocess без пустых векторов + статусы | **done** (step 1) | `artifacts/20261207-041-step1/` |
| TEST-01 | `pytest tests/unit` в dev | **done** (199+ unit incl. admin system) | `artifacts/20261207-041-step1/pytest-unit.txt` |
| Q-01 | Eval ≥ 50 | **done** (134 typed) | `artifacts/20261207-041-step2/eval-manifest.json` |
| Q-02 | LLM-судья | **partial** (parser+fallback; live 503) | `artifacts/20261207-041-step2/` |
| Q-03 | Graph-guard | **partial** (code; A/B not_run) | `graph_guard.py` |
| Citations | Универсальный формат + verify | **partial** (code+unit; live 503) | `citation_format.py` |
| Top-5 | retrieved fragments in API | **partial** (code+unit; live 503) | chat `retrieved` |
| UI-05 | Устаревшая оценка 0.0 | **done** (UI) / recompute not_run | `apps/web/app.js` |
| UI-01…04 | System/launcher/graph labels | **done** (step 3) | `artifacts/20261207-041-step3/` |
| R1-verify | Setup elevation | **partial**/blocked UAC | `artifacts/20261207-041-step3/r1-*` |
| fix2 LLM 503 UX | retry + RU message | **done** `838d9e2` | `artifacts/20261207-041-fix2-step1/` |

## После 0.4.0

- Graph-guard / UUID-only neighbors
- Онтология 0.5
- PDF/OCR
- Скорость эмбеддингов / zero-ratio reprocess UX — частично закрыто EMB-01
- Выбор папки установки в Setup

## Заблокировано (ждёт Anton)

- B4 / Q11 (fastagg)
- push / tag / GHCR / GitHub Release
- AppId Inno

## Журнал решений Anton

- 2026-12-04: пароль при апгрейде сохранять; clean install = admin/admin
- 2026-12-04: граф — помощник; пустой граф → обычный поиск
- 2026-12-04: автономный прогон fix steps 1–3 без push/tag
- 2026-12-04: Leiden разрешён; прочие новые prod deps/migrations — нет


