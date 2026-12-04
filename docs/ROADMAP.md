# ROADMAP (local RAG 0.4.0)

Статус: **0.4.0 в работе, не выпущено**. Источник решений: `ROADMAP_local_RAG_RTX5060Ti_16GB.md` + прогон `_prompts_0.4.0_fix`.

## Сейчас (fix blockers)

| ID | Тема | Статус |
| --- | --- | --- |
| Q-metric | Рабочая метрика качества + валидация | done (fix step 1) |
| Eval E2E | Идемпотентный synth, dedupe, add/replace/delete | done (fix step 1) |
| A/B | Baseline vs final, graph on/off | done (fix step 1; fact sample) |
| R1 | Пароль сохраняется при апгрейде | open → fix step 2/3 |
| R2 | Обновление из программы (локальный источник) | open → fix step 2 |
| Q6-LLM | LLM rewrite (не только heuristic) | open → fix step 2 |
| pytest | `tests/unit` полный прогон | open → fix step 2 |
| Live Anton | Восстановить вход + re-upgrade | open → fix step 3 |
| Setup UX | Папка установки, embeddings status, rebuild Setup | open → fix step 3 |

## Заблокировано (ждёт Anton)

- B4 / Q11 (fastagg)
- push / tag / GHCR / GitHub Release
- AppId Inno

## После 0.4.0 (идеи)

- Улучшить автонабор eval (меньше шаблонных «начало фрагмента»)
- Стабильный LLM-judge или отдельная роль
- Чистка graph neighbor ids (`theme:`/`author:`) до UUID-only в assist
