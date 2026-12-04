# SUMMARY — RAG-5060 0.4.0 fix blockers (автономный прогон)

Репозиторий: `D:/RAG 5060`, ветка `feature/document-graph`. Версия **0.4.0 не выпущена**. Push/tag/GHCR — **не делались**.

## 1. Блокеры

| Блокер | Статус | Сырой вывод |
| --- | --- | --- |
| Метрика качества 0.0 | **passed** | `artifacts/20261204-040-fix-step1/validate_metric_noj.json`, `REPORT.md` |
| Eval идемпотентность + E2E add/replace/delete | **passed** | `artifacts/20261204-040-fix-step1/synth*.json`, `e2e-eval-*.json` |
| Baseline vs итог / graph A/B | **passed** | `baseline.json`/`final.json`/`graph_*.json` (~0.22 fact) |
| R1 пароль (test3) | **passed** | `artifacts/20261204-040-fix-step2/r1-restart-result.json` |
| R1 пароль (live) | **passed** | `artifacts/20261204-040-fix-step3/live-password-restored.json`, `live-after-recreate.json` |
| R2 in-app update | **partial** | check+SHA: step2 `r2-updates-check*.json`; apply 0.3→0.4 **not_run** |
| Q6 LLM rewrite | **passed** (fallback) | `q6-rewrite-compare.json` |
| pytest unit | **partial** | `pytest-per-file.json` |
| docs/ROADMAP.md | **passed** | `docs/ROADMAP.md` |
| Выбор папки Setup | **partial** | iss `UsePreviousAppDir`; GUI screenshot not_run |
| Нулевые эмбеддинги UX | **passed** (code+unit) | `reprocess.py`, `pytest-embed-status.txt` |
| Setup.exe 0.4.0 rebuild | **passed** | SHA256 `e8287b9098d5662a0c4e2e4401425c9f447296e58a371e16a9edeab5bc7d5998` |

## 2. Качество

| Вариант | score (n=10 fact) |
| --- | --- |
| baseline (fts, graph off) | 0.223 |
| final (bm25, graph on) | 0.221 |
| graph_on | 0.221 |
| graph_off | 0.230 |

Валидация метрики без judge: **10/10** (`validate_metric_noj.json`). Judge на Coder — error → blend fallback.

## 3. B/C/Q/F/R (обновление к прошлому SUMMARY)

| ID | Было | Стало |
| --- | --- | --- |
| B1–B3, R3 | passed | passed |
| F5 score 0.0 | broken metric | **fixed** metric |
| B5 eval | partial | **passed** E2E |
| Q1–Q10 | слово «passed» | сырые JSON в fix-step1/2 (Q3 edges empty on test2 → step4 sample) |
| Q6 | heuristic only | heuristic + llm mode |
| R1 | failed live | **fixed** |
| R2 | not_run | partial (local feed) |
| R4 | passed | passed |
| B4/Q11 | blocked | blocked (Anton) |

## 4. Git

```
git log --oneline 1211ead..HEAD
```
см. `artifacts/20261204-040-fix-step3/git-log-since-1211ead.txt` (+ коммиты fix step1–3).

`git ls-remote --tags origin`: только `v0.2.0`, `v0.3.0`.

## 5. Live D:\RAG5060

- Версия: **0.4.0**
- Пароль: работает **24-символьный из `config\rag.env`** (после restore); `admin` → 401
- Документов: **1059**
- Бэкап: `D:\RAG5060\backups\fix-step3-20261204-180043`
- Setup `/SILENT` exit 1 (elevation) — API recreate с новым образом подтвердил сохранение пароля

## 6. Ждёт Anton

- `git push`, `git tag v0.4.0`, GitHub Release, GHCR publish
- B4 / Q11 (fastagg)
- R2 полный apply с 0.3.x
- GUI проверка страницы папки на clean install
- Подтверждение, что restored пароль — именно тот, что нужен (совпадает с rag.env)

## 7. Команды релиза (только Anton, после явного решения)

```cmd
cd /d "D:\RAG 5060"
git status -sb
git push origin feature/document-graph
git tag v0.4.0
git push origin v0.4.0
```

Публикация Setup/GHCR — по вашему обычному пайплайну релиза; локальный Setup уже:

`D:\RAG 5060\dist\installer\RAG5060-Setup-0.4.0.exe`  
SHA256 `e8287b9098d5662a0c4e2e4401425c9f447296e58a371e16a9edeab5bc7d5998`
