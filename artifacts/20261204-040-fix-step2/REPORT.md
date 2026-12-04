# Шаг 2 fix — R1 пароль, R2 local feed, Q6 LLM, pytest, ROADMAP, Q-evidence

## Git

- toplevel: `D:/RAG 5060`
- branch: `feature/document-graph`
- после коммита шага: см. `git log -3`
- tags origin: только `v0.2.0`, `v0.3.0` (без новых)

## 2.1 R1 пароль

**Fix:** `apps/api/bootstrap.py` — существующий admin **никогда** не перехешируется из `ADMIN_PASSWORD`. Env только для first create.  
`auth.change-password` → best-effort sync `password_env.py`.  
`scripts/update.ps1` читает `config\rag.env` и не валит update при stale smoke login.

**Проверка test3 `:28083`:**
1. Смена пароля UI → custom
2. `rag.env` принудительно `ADMIN_PASSWORD=admin`
3. `docker restart` API с новым bootstrap
4. custom → **200**, admin → **401**

Сырьё: `artifacts/20261204-040-fix-step2/r1-restart-result.json`, `r1-bootstrap-lines.txt` (`password left unchanged`), `r1-password-meta.json` (только len/sha).

Чистая установка admin/admin на test3 уже была (health warning default password) — `r1-login-before.json`.

Setup full upgrade 0.3→0.4 с новым образом — **partial**: код готов, пересборка Setup/образа → step 3.

## 2.2 R2 обновление из программы

| Проверка | Статус | Доказательство |
| --- | --- | --- |
| Local feed HTTP | passed | `update-feed/latest.json` на `:28765` |
| `UPDATE_FEED_URL` / AppSetting | passed | `apps/api/routers/admin.py` updates/check |
| check JSON | passed | `r2-updates-check.json` (setup_url + sha256) |
| newer 0.3.1→0.4.0 | partial | `r2-updates-check-from-0.3.1.json` (стенды уже 0.4.0) |
| apply E2E 0.3→0.4 | not_run | нет чистой 0.3 на test3 без деструктива; в step 3 |
| SHA mismatch gate | passed | `r2-sha-mismatch-dryrun.json` + `r2-update-ps1-sha-lines.txt` |
| bad sha feed | passed | `r2-updates-check-bad-sha.json` (sha256=0…) |

## 2.3 Q6 LLM rewrite

- Mode AppSetting `query_rewrite_mode`: `heuristic|llm`
- LLM path + heuristic fallback (`query_rewrite.py`)
- Chat: `q6-rewrite-compare.json` — heuristic rewrite на «а он…»
- Direct LLM: нестабилен на Coder → часто `fallback_from=llm`; при успехе used_llm=true (см. docker probe в логах шага)

## 2.4 pytest

Dev: `requirements-dev.txt`, `Dockerfile.test`, venv `D:\Caches\venvs\rag5060-dev`.

Пофайловый прогон (90s timeout): `pytest-per-file.json`

- OK: большинство graph/quality/retrieval/aliases/…
- FAIL: `test_answer_guard*.py`, `test_graph_topics.py`, `test_policy_engine.py`
- TIMEOUT: `test_auth_login.py`, `test_health.py`, `test_graph_topics_api.py` (ждут живые сервисы/сеть)

Полный monolithic run обрывался ~85% без summary (окружение) — evidence = per-file.

## 2.5 ROADMAP

`docs/ROADMAP.md` создан/обновлён (`git ls-files docs/ROADMAP.md`).

## 2.6 Q1–Q10 evidence (test2)

| Пункт | Файл |
| --- | --- |
| Q1 | `q1-nodes.json` |
| Q2 | `q2-system.json`, `q2-levels.json` |
| Q3 | edges list пуст на test2 сейчас (`q3-edges.json`); evidence 0 — **failed/empty** на этом стенде |
| Q5/Q8/Q10 | `q8-overview.json`, `q10-fact.json`, `q10-list.json` + step1 A/B |
| Q6 | `q6-rewrite-compare.json` |
| Q9 | `q9-ood.json` (hallucination на probe leftovers — noted) |
| F3 | rewrite meta history_turns |

## Приёмка

| Пункт | Статус |
| --- | --- |
| R1 чистая | passed (admin/admin before change) |
| R1 апгрейд drift | passed (restart + env=admin) |
| R1 UI password | passed (change-password + restart) |
| R2 check local | passed |
| R2 apply | not_run |
| R2 rollback SHA | passed (dry-run gate) |
| Q6 LLM | passed (code+fallback; LLM flaky) |
| pytest | partial |
| ROADMAP | passed |
| Q1–Q10 | partial (Q3 empty on test2) |

## Открыто Anton / step 3

1. Пересобрать API image + Setup 0.4.0 с bootstrap fix; полный Setup upgrade на test3/live.
2. R2 apply с 0.3.x snapshot.
3. Починить/скипнуть TIMEOUT unit-тесты без живых сервисов.
