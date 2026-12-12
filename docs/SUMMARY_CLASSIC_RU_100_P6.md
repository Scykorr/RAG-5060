# SUMMARY — classic-ru-100 после 0.4.2-part6

Ветка `0.4.2-quality-laptop`. HEAD **`8559026`** (основной срез `8cd0db6` + follow-ups). Откат **`pre042p6`** → `ff3c450`. Pytest **313 passed**, 0 failed / 0 errors / 0 KI. Push нет.

Стенд: после part5 индекс был засорён zero-vector `classic_ru_*` (~3.4k docs). Без `reset-rag`: tombstone + wipe `chunks_v1` + re-upload **134** em-dash docs → снова **134 / 7203 / zero_vectors=0**, `retrieval_filename_prefix=""`, `chat_prompt_mode=general`, `quality_auto_improve=0`.

## 1. Диагностика `eval_out_p5` (до фикса)

| Зона | Находка |
| --- | --- |
| **catalog (10)** | Intent не срабатывал: `extract_quoted_title` глотал «произведения Пушкина есть в базе…» как title → `not quoted` блокировал catalog → hybrid + LLM `не найдено` при живом top5 автора. |
| **overview (8)** | Часто hard-pin на первую «кавычку» / author_pin; gold улетал из top5; часть вопросов уходила в summarize одной повести. |
| **false_refusal** | ~46 LLM/`not_found` с текстом отказа, ~10 Python `answer_guard` (`support_after:0`, `grounded_ratio`, `no_grounded_sentences`); `ret_n=0` редкий после part5. |
| **unanswerable** | CL081/CL082: LLM/extractive отвечали по соседнему контексту (портной / карты), attribute не требовался в evidence. |

## 2. Что починили

1. **Catalog:** не глотать inventory-хвосты как title; inventory RU-запросы → детерминированный список из active docs (`Автор —/–/-`, `author_key`, genre/homonym/corpus); без LLM; пустой список → честный `not_found`; filenames в retrieval для `source_hit@5`.
2. **Overview:** multi-quote → soft pin / `author_overview`; thematic curation («посвящены…») не сваливается в голый catalog dump.
3. **answer_guard:** attribute-gate (цвет/телефон/…) требует явных evidence-stem’ов; `support_after` не режет grounded paraphrase с цитатами; color не путается с «черной лестницей».

## 3. Метрики Baseline → p5 → p6

| Метрика | Baseline | p5 | p6 |
| --- | ---: | ---: | ---: |
| source_hit@5 overall | 0.600 | **0.800** | 0.787 |
| — fact | 0.660 | **0.900** | 0.780 |
| — catalog | 0.700 | 0.700 | **0.800** |
| — multi_hop | 0.500 | **0.833** | 0.750 |
| — overview | 0.250 | 0.250 | **0.875** |
| — омонимы (n=5) | 0.600 | **1.000** | 0.800 |
| ret_n=0 (non-catalog empty) | 33 | **3** | 4 |
| citation_hit | 0.125 | **0.225** | 0.175 |
| answerable ok | 0.050 | 0.087 | **0.138** |
| catalog answer_ok | 0.000 | 0.000 | **0.600** |
| false_refusal | 0.825 | 0.700 | **0.675** |
| refusal_acc negatives | **0.950** | 0.900 | **0.950** |
| unanswerable | 0.900 | 0.800 | **0.900** |
| parametric_trap | **1.000** | **1.000** | **1.000** |
| extractive_on_negatives | **0** | **0** | **0** |
| latency mean / p50 / p95 | 3.03 / 1.75 / 10.68 | 5.31 / 3.87 / 12.40 | 4.64 / 2.90 / 12.04 |

## 4. Вывод

part6 закрыл главный pipeline-баг catalog (0% → **60% answer_ok**, path=`catalog`) и сильно поднял overview retrieval (**0.25 → 0.875** source_hit@5). Отказы: `false_refusal` чуть ниже p5, `unanswerable` вернули к **0.9**, `parametric_trap=1.0`, extractive на негативах **0**. Overall source_hit чуть ниже пика p5 из‑за пересбора корпуса/чанков; следующий срез — answer_ok на overview/multi_hop без corpus-overfit.
