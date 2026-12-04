# Шаг 1 fix — метрика качества, идемпотентный eval, E2E, baseline/A/B

## Git / репозиторий

- toplevel: `D:/RAG 5060`
- branch: `feature/document-graph`
- HEAD до коммита шага: `f559f8b`
- tags origin до/после: `artifacts/20261204-040-fix-step1/tags-before.txt` = `tags-after.txt` (только `v0.2.0`, `v0.3.0`)

## Диагностика score 0.0 (прошлый прогон)

Причина: `contain_hit` / exact-ish сравнение ответа с эталоном-цитатой чанка (часто заголовок `# Автор…`). Парафраз LLM почти никогда не содержит полный gold → score 0/N.

Сырые примеры после новой метрики: `artifacts/20261204-040-fix-step1/metric-diagnosis-examples.json`.

## Метрика (код)

- `apps/api/services/quality_scoring.py`: `hit@k` / `recall@k` / `doc_hit@k`, RU token-F1, emb cosine (bge-m3), LLM-judge; primary = judge label, иначе `_blend()` (F1+emb+hit@5[+contain]).
- Gold в JSONB: `{text, chunk_id, document_id, chunk_ids}`.
- UI компоненты: `apps/web/app.js` (F1 / hit@5 / judge proxy).
- Eval answer: extractive fallback если LLM вернул пустую строку (`quality_loop._answer_once`).

## Валидация метрики

| Режим | Файл | Результат |
| --- | --- | --- |
| Без LLM-judge (blend) | `artifacts/20261204-040-fix-step1/validate_metric_noj.json` | **10/10**: good≥0.45, bad≤0.35, `agree_rate=1.0` |
| С LLM-judge | `artifacts/20261204-040-fix-step1/validate_metric.json` | judge `error` на всех → score 0 до fallback; **failed** как judge agreement |

Вывод: answer-level F1/emb валидны; LLM-judge на Coder нестабилен → в проде primary падает на blend (уже в коде).

## Идемпотентность / дедуп (test2 `:28082`)

| Проверка | Файл | Статус |
| --- | --- | --- |
| Synth ×2 | `synth1.json`, `synth2.json`, `synth-before-total.txt`/`synth-after-total.txt` | **passed** — total 102→102, `added=0` |
| Dedupe | `dedupe.json`, `dedupe-rerun.json` | **passed** — `removed_count=0` (дублей по norm(q)+document_id нет) |
| Enrich gold | `enrich-gold.json` | **passed** |

## E2E документы

| Сценарий | Файл | Статус |
| --- | --- | --- |
| +1 и batch (+3) | `e2e-eval-before.json`, `e2e-docs.json`, `e2e-synth-after-add.json`, `e2e-eval-after-add.json` | **passed** — +3 вопроса только по новым doc id; old 102/102 |
| Замена (resynth doc) | `e2e-replace-*.txt`, `e2e-eval-after-replace.json`, `e2e-replace-resynth.txt` | **passed** — id вопроса документа сменился; чужие сохранены |
| Удаление | `e2e-eval-after-delete.json` | **passed** — total 102, probe items 0, before ids 102/102 |

API: `POST /api/admin/quality/eval-set/resynth-document`.

## Baseline vs итог и A/B граф (один набор 10 id)

Способ baseline: флаги `graph_assist_enabled=0`, `LEXICAL_RANKER=fts` на текущем коде 0.4.0 (не checkout `1211ead`).  
Итог / graph_on: `graph_assist_enabled=1`, `bm25`. graph_off: graph=0, `bm25`.  
Judge выключен (blend). Ids: `eval-ids-ab.txt`.

| Вариант | score | mean_emb | mean_hit@5 | Файл |
| --- | --- | --- | --- | --- |
| baseline | 0.223 | 0.669 | 0.0 | `baseline.json`, `answers-baseline.md` |
| final | 0.221 | 0.659 | 0.0 | `final.json`, `answers-final.md` |
| graph_on | 0.221 | 0.659 | 0.0 | `graph_on.json`, `answers-graph_on.md` |
| graph_off | 0.230 | 0.675 | 0.0 | `graph_off.json`, `answers_graph_off.md` → `answers-graph_off.md` |

По типам: весь sample = **fact** (автонабор «Что сказано в начале фрагмента?»); graph-assist для fact не включается → A/B ≈ равенство ожидаемо. hit@5=0: gold chunk редко в top-k при размытом вопросе.

### По типам (рекомендация)

| Тип | n в A/B | baseline | итог | с графом | без графа |
| --- | --- | --- | --- | --- | --- |
| fact | 10 | 0.223 | 0.221 | 0.221 | 0.230 |
| overview / link | 0 в eval sample | — | — | см. chat probe | — |

Рекомендация: graph-assist оставить для overview/link; на fact не влияет.

## Graph-guard

- Пустые seeds → `used_graph=false`: `graph-guard-service.json`
- Fact intent → `is_graph_intent=false`
- Link/summarize chat: `graph-guard-chat-link.json` — `quality.retrieval.graph.used_graph=true`, ответ всё равно обычным путём («недостаточно данных…» при слабом cover)

## Приёмка

| Пункт | Статус | Доказательство |
| --- | --- | --- |
| Диагностика 0.0 | passed | этот отчёт + `metric-diagnosis-examples.json` |
| Метрика retrieval+answer | passed | `quality_scoring.py`, JSON runs |
| Валидация ≥10 | passed (без judge) / failed (judge) | `validate_metric_noj.json` / `validate_metric.json` |
| Идемпотентность | passed | `synth1.json`/`synth2.json` |
| Дедупликация | passed | `dedupe*.json` |
| Инкремент E2E | passed | `e2e-eval-after-add.json` |
| Замена E2E | passed | `e2e-eval-after-replace.json` |
| Удаление E2E | passed | `e2e-eval-after-delete.json` |
| Baseline vs итог | passed | `baseline.json`/`final.json` (ненулевые) |
| A/B граф | passed (fact≈equal) | `graph_on.json`/`graph_off.json` + chat probe |
| Git один коммит / без push | passed после коммита | `git log` / tags |

## Открытые вопросы Anton

1. LLM-judge на Qwen3-Coder часто `error` — оставить blend primary или отдельная judge-роль/промпт?
2. Автонабор даёт слишком много «Что сказано в начале фрагмента?» → слабый hit@k; ужесточить промпт синтеза?
3. Graph neighbors включают `theme:`/`author:` ids — UUID-фильтр уже есть; чистить индекс?

## Не сделано

- Полный откат кода на `1211ead` для baseline — не нужен при флаговом baseline; помечено.
- Judge agreement ≥10 — blocked нестабильностью judge.
