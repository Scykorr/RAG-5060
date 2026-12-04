# 0.4.0 step 4 — Q1–Q4 graph

**Repo:** `D:/RAG 5060` · `feature/document-graph`  
**Стек:** `rag5060test2` `:28082`

## Приёмка

| Пункт | Статус | Доказательство |
| --- | --- | --- |
| Q1 entity graph | **passed** | `entities-extract.json` — 12 nodes / 12 edges с provenance quote |
| Q2 Leiden+fallback | **passed** | `system-graph-cluster.json` algorithm=`leiden`; Louvain fallback in `graph_cluster.py` |
| Q3 provenance | **passed** | `evidence-sample.json` — **18/18** edges с quote/snippet/chunk |
| Q4 incremental | **passed** (API) | `GRAPH_AUTO_REBUILD` default **true**; `incremental-rebuild.json` started mode=auto |
| Качество | **not_run** full re-eval | floor step3=0.0; entity/leiden не меняют extractive gold |
| Git | коммит step4 | без push/тегов |

## Заметки

- Зависимости: `python-igraph==0.11.8`, `leidenalg==0.10.2` в `requirements.txt`; в test2 поставлены `pip install` в контейнер (образ Dockerfile обновлён для полной пересборки).
- LLM-extract сущностей часто пустой на Coder → heuristic `extract_entity_candidates` + merge.
- `docs/ROADMAP.md` в репо отсутствует.
