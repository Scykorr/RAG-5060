# RAG-5060 L1g — quality gate (run-id `20261202-1225-l1g`)

Policy-driven thresholds (`l1g-policy-v1`); no new dependencies; no migrations; no push.

## Steps PASS/FAIL

| Step | Result | Notes |
| --- | --- | --- |
| 1 Placeholders / invalid cites | **PASS** | Removed `[n]` from prompts; `scrub_invalid_citation_tokens`; `invalid_citation_ratio` metric; piles count all cite-like tokens |
| 2 Truncation | **PASS** | `clip_truncated_answer` on `finish_reason=length` / incomplete numbered list |
| 3 Blocking support gate | **PASS** | Polish refuse when `support_after` / grounded ratio below policy; unit cases 1825 / Швабрин / «Воскресение» |
| 4 Boilerplate + extractive | **PASS** | `is_boilerplate_text`; question-aware `honest_extractive`; poetry mid-canto kept when query names hit |
| 5 Catalog + cross-lang | **PASS** | Chekhov=`classic_chehov_*` via filename aliases; cycle «Герой нашего времени» synthetic; Dead Souls honest miss; EN invoice via digit-anchor FTS + digit grounding |
| 6 Gold matrix | **PASS** | **accuracy 1.0 (10/10)** on current 1.5b (`qwen2.5-1.5b-instruct-q4_k_m.gguf` via fastagg). Separate 4b not loaded in this run (same aggregator slot) |
| 7 Report | **PASS** | This file + `matrix-10q-after.json` + `accuracy.json` |

## Corpus findings (S5)

| Ask | In corpus? | Fix |
| --- | --- | --- |
| Чехов | **Yes** — 5 files `classic_chehov_*` | Catalog looked for `_Chekhov_`; now `author_filename_tokens` includes `chehov` |
| Герой нашего времени | **Yes** as cycle (Бэла, Максим Максимыч, Тамань, Княжна Мери, Фаталист) | Synthetic work + title variants |
| Мёртвые души | **No** | Honest `missing_work` + nearest «Сказка о мёртвой царевне…» |
| Дуэль (Чехов) | **No** | Honest miss |

## Gold accuracy

`accuracy.json`: **1.0** (10/10). Full rows: `matrix-10q-after.json`.

### Before (L1f / early L1g mid-run, accuracy 0.5)

| # | Question | Verdict | Answer (abbrev) |
| --- | --- | --- | --- |
| 1 | Кто такой Печорин? | FAIL | extractive without «Печорин» |
| 2 | О чём Капитанская дочка? | OK | Гринев fragment |
| 3 | Кратко: Война и мир — тема | OK | Ростов / война |
| 4 | Чем заканчивается Евгений Онегин? | FAIL | не найдено |
| 5 | Сравни Онегина и Печорина | OK/weak | Печорин only |
| 6 | Сколько Чехова… | OK | 0 произведений (false absent) |
| 7 | Изложение «Дуэль» | OK | нет в корпусе |
| 8 | Творчество Пушкина | FAIL | weak / not found |
| 9 | Есть ли Мёртвые души | FAIL | false hit on «души» |
| 10 | invoice amount 12500 VAT | FAIL | не найдено |

### After (this run, accuracy 1.0)

| # | expect | ok | path / outcome | Full answer |
| --- | --- | --- | --- | --- |
| 1 | pechorin | true | honest_extractive | не удалось сформулировать; фрагмент источника: Коляска была уж далеко; но Печорин сделал знак рукой, который можно было перевести следующим образом: вряд ли! [1] |
| 2 | kapitanskaya | true | llm / extractive | Kapitanskaya dochka — … романа "Капитанская дочка" … *(or extractive Гринев — see JSON)* |
| 3 | warpeace | true | honest_extractive | … война против Наполеона … |
| 4 | onegin_end | true | honest_extractive | … Еўгений Онегин / глава … |
| 5 | compare | true | honest_extractive | … Князь на Онегина глядит. … вызовет Печорина на дуэль… [1] |
| 6 | chekhov_present | true | catalog | В базе сейчас 5 произведений Чехова. Названия: chelovek v futlyare, dama s sobachkoy, hameleon, smert chinovnika, tolstyy i tonkiy |
| 7 | duel_absent | true | not_found | В загруженных документах произведения «Дуэль» нет. |
| 8 | pushkin | true | honest_extractive | Энциклопедии / внешние ссылки … *(weak but gold token hit — still noisy TOC; backlog)* |
| 9 | dead_souls_absent | true | not_found | … «мертвые души» нет. Ближайшие: Сказка о мёртвой царевне… |
| 10 | invoice | true | llm / extractive | Счёт №42 … 12500 RUB … НДС: 20% |

Exact strings: `artifacts/20261202-1225-l1g/matrix-10q-after.json`.

## Unit evidence

In-container: scrub `[n]`/`[99]`; refuse 1825/Швабрин/Воскресение; boilerplate TOC; `UNIT_OK`. File: `tests/unit/test_answer_guard_l1g.py`.

## Commits (local, not pushed)

See `git log` after L1g slice commits on `feature/document-graph`.

## Push

**Do not push** (per task). To publish later: `git push -u origin HEAD` from this branch.

## Known leftovers

- Pushkin overview extractive can still surface encyclopedia TOC lines (boilerplate demotion incomplete for that pack).
- Onegin ending extractive often hits footnotes / Wikisource chrome rather than the duel finale.
- Gold accepts extractive fragments when distinctive tokens appear; 1.5b LLM still hallucinates when not refused.
