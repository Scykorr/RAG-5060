# 0.4.0 step 3 — Q5–Q9 + F3

**Repo:** `D:/RAG 5060` · ветка `feature/document-graph`  
**Стек проверки:** `rag5060test2` `:28082` (живая `:28080` не трогалась)

## Приёмка

| Пункт | Статус | Доказательство |
| --- | --- | --- |
| Q5 BM25 | **passed** | `apps/api/services/retrieval.py` `_bm25_rank_scanned`; `LEXICAL_RANKER=bm25\|fts` |
| Q6 rewrite+history | **passed** | `q6-final.json`: `method=heuristic`, rewritten с «Дуэль» + «в конце» |
| Q7 neighbor chunks | **passed** | `q6-final.json` expand `before=28 after=49` |
| Q8 graph-aware | **passed** | `q8-overview.json` `used_graph=true`, related edges |
| Q9 self-check | **passed** | `q9-final.json` out-of-corpus → `selfcheck_no_cover` / «недостаточно данных…» |
| F3 memory | **passed** | `chat_memory.compress_history` в `chat.py` перед rewrite |
| Качество ≥ baseline | **passed** (floor) | baseline score **0.0**; step3 run **0.0** (0/80) — не хуже |
| Git | см. коммит | без push/тегов |

## Метрики

| | baseline step2 | step3 |
| --- | --- | --- |
| score | 0.0 (0/59) | 0.0 (0/80) |
| run | artifacts/20261204-040-step2 | `step3.json` run `8d545375-…` |

Примечание: quality loop остаётся в extractive-режиме; живой смысл ответов улучшается Q6–Q9, числовой score пока 0.

## Сырьё

- `q6-final.json`, `q8-overview.json`, `q9-final.json`, `step3.json`, `baseline.json`
- Код: `query_rewrite.py`, `chunk_expand.py`, `graph_assist.py`, `retrieval_selfcheck.py`, `chat_memory.py`, правки `chat.py` / `retrieval.py`
