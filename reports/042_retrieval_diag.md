# 042 retrieval diagnosis (part3) — 34 misses source_hit@5=0

База: ветка `0.4.2-quality-laptop`, HEAD **`a641eac`**, прогон [`artifacts/042_full102/graph_off/`](../artifacts/042_full102/graph_off/).  
Живой зонд чата + bare `hybrid_retrieve`: [`artifacts/042_full102_p3/`](../artifacts/042_full102_p3/).

## 1. Главный вывод

Почти все gold-документы **уже есть** в dense/fused/rerank пуле голого `hybrid_retrieve` по сырому вопросу (`would_hit_now` на 31/34).  
Промахи в eval идут из **обёртки чата / intent**, а не из «реранкер выкинул gold из RRF».

| Где теряется gold | Суть | Примеры |
| --- | --- | --- |
| **г) Ложный short-circuit** | intent → `catalog` / `missing_work` → retrieve не вызывается → `top_docs=[]` | Q021, Q040, Q060 (catalog); Q056 (missing_work «Метель») |
| **Чужая тема / сосед** | pack-prefix принят за `author_key`, character-cycle раздувает `work_stems`, soft work-pin OR-матчит чужие файлы | Q001→Камбоджа; Q012→Бремен; Q020→Сталин; Q009→Новая Зеландия |
| **а) Rewrite** | на этих 34 LLM-rewrite не использовался (`method=none`) | — |
| **б) Dense/BM25 top-20** | редко: gold не в fused (1 кейс) | Q054 `lost_in_fusion` (lex hit, dense miss) |
| **в) Rerank/diversify** | редко на голом hybrid | Q001, Q074 `lost_after_rerank_diversify` |

## 2. Шесть пустых выдач

| ID | Intent на живом chat | Почему пусто |
| --- | --- | --- |
| Q021 | `catalog` + `author_key=testkit` | «Сколько…» + pack-slug как автор → catalog, 0 произведений |
| Q040 | `catalog` + testkit | то же |
| Q056 | `missing_work` для «Метель» | quoted title не матчил «Метель, часть 1» → отказ без retrieve |
| Q060 | `catalog` + testkit | «Какие…» + ложный author |
| (+2 из 6 в полном прогоне) | тот же класс | catalog / missing_work short-circuit |

Это **не** score_cutoff и не пустой RRF: hybrid по сырому вопросу поднимает gold (Марс, iPhone 7, Метель ч.1, ФЗ о банках).

## 3. «Чужая тема» и соседи

Корневая цепочка (общий механизм, не Q-specific):

1. `_parse_filename("pack_topic__Title")` брал **pack** как `author_key`.
2. Слабый character-hit + `character_cycle` при общем pack-author склеивал **весь корпус** в `work_stems`.
3. Soft work-pin: `_name_ok` = любой stem ⊂ filename → всплывали чужие topic-файлы.
4. Evidence/selfcheck честно отказывали → `not_found`, но в top-5 уже чужой документ (source_hit@5=0).

## 4. Сырая раскладка loss_stage (bare hybrid, 34)

Из [`retrieval_stage_diag.json`](../artifacts/042_full102_p3/retrieval_stage_diag.json):

| loss_stage | N |
| --- | ---: |
| would_hit_now | 31 |
| lost_after_rerank_diversify | 2 |
| lost_in_fusion | 1 |

## 5. Что чиним общими механизмами (без зашивки Q/имён testkit)

- pack/collection slug ≠ literary author; нет character-cycle по pack.
- catalog только при реальном author из aliases + литературных cue («произведен/в базе…»), не на голом «сколько».
- quoted title: whole-word containment («Метель» ⊂ «…Метель, часть 1»).
- stage diagnostics в `quality.retrieval`: dense/bm25/fused/reranked + `query_rewritten` + `filters_applied`.
- параллельный поиск по сырому запросу при rewrite; last-resort снятие pin при пустой выдаче.
- усиление title/filename в RRF boost + heuristic; diversify — сначала уникальные документы.
