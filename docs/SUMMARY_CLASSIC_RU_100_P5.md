# SUMMARY — classic-ru-100 после 0.4.2-part5

Ветка `0.4.2-quality-laptop`. HEAD **`2a2e048`**. Основной срез `dc6112a` + label echo + SUMMARY + **`apply_recipe` не трогает `chat_prompt_mode`**. Git-тег отката **`pre042p5`** → `23267d8`. Push нет.

## 1. Pytest / стенд / индекс / prefix

| Проверка | Результат |
| --- | --- |
| Unit pytest | **302 passed**, 0 failed / 0 errors / 0 KI (`tests/unit`) |
| `/api/health` | ok, ready; emb `bge-m3-Q8_0`; collection **`chunks_v1`** |
| Индекс | **134** active docs / **7203** active chunks / **`zero_vectors=0`** на active (Qdrant points 9994 incl. tombstones) |
| `retrieval_filename_prefix` | **`""`** в `app_settings` до и после `docker restart api` |
| `chat_prompt_mode` | **`general`** (штатный LLM-путь; baseline был extractive) |
| Graph topics rebuild | `scope=topics&sync=true`, `assign_mode=full`, noop=false |

## 2. Что починили (общие RU-фиксы)

1. **Падежи / short-circuit:** `stem_ru` в `work_index`; убран жёсткий `missing_work` short-circuit — всегда hybrid search.
2. **Имена файлов / catalog:** `_parse_filename` для `Автор —/–/- Название`; catalog по word-boundary/stem + `author_key`, не только `%_tok_%`.
3. **work_pin:** омоним с автором → keep author; soft pin = RRF/rerank boost без выкидывания hybrid-пула.
4. **false_refusal:** eval на `general` + мягче evidence meta-stems / `min_key_cover=0.4`; negatives остаются на answer_guard.
5. **Граф / prefix:** фильтр эха промпта + `dedupe_wordforms`; `sync_active_retrieval_prefixes` больше не откатывается на registry-only `testkit_`.
6. **Auto-improve:** `apply_recipe` меняет только retrieve_limit/scan — после рестарта больше не форсирует `extractive`.

## 3. Подписи кластеров после rebuild (без эха)

- алеко, гарем, хаджи
- князь, баронесс, альбер
- художник, проспект, превосходительство
- козак, колдун, хлопцев, свитк
- архиерей, татары, колодках
- мама, гимназии, бабушка
- штабс, очевидно, кишк
- графин, арап, смотритель, поминутно
- гусь, горбач, матрасик
- саней, лошадь, пегий, ямщик
- костюм, шляпа, штабс, штат
- лодку, слепой, волны

## 4. До (baseline classic-ru-100) vs После (part5)

Прогон: 100q, `graph_off`. Baseline: `artifacts/classic_ru_100/eval_out/` (extractive). P5: `artifacts/classic_ru_100/eval_out_p5/` (general).

| Метрика | До | После (p5) |
| --- | ---: | ---: |
| source_hit@5 overall | 0.600 | **0.800** |
| — fact | 0.660 | **0.900** |
| — catalog | 0.700 | 0.700 |
| — multi_hop | 0.500 | **0.833** |
| — overview | 0.250 | 0.250 |
| — омонимы (n=5) | 0.600 | **1.000** |
| ret_n=0 | 33 | **3** |
| citation_hit | 0.125 | **0.225** |
| answerable ok | 0.050 | **0.087** |
| false_refusal (answerable) | 0.825 | **0.700** |
| refusal_acc negatives | **0.950** | 0.900 |
| — unanswerable | 0.900 | 0.800 |
| — parametric_trap | **1.000** | **1.000** |
| extractive_on_negatives | **0** | **0** (paths: llm/not_found only) |
| latency mean / p50 / p95 | 3.03 / 1.75 / 10.68 | 5.31 / 3.87 / 12.40 |

## 5. Вывод

part5 дал **+20 п.п. source_hit@5**, **ret_n=0: 33→3**, омонимы **0.6→1.0**, снижение false_refusal при сохранении **parametric_trap=100%** и **extractive_on_negatives=0**. Подписи графа очищены от эха промпта. Catalog answer_ok пока 0 (intent/route всё ещё часто уходит в hybrid+not_found) — следующий срез, без подгонки под конкретные названия корпуса.
