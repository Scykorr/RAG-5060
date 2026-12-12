# SUMMARY — classic-ru-100 на стенде RAG5060 (сборка 0.4.2)

Стенд: `http://127.0.0.1:28080` (compose `rag5060`), репо ветка `0.4.2-quality-laptop`.
Код RAG-5060 **не менялся**. Прогон: `graph_off`, chat-eval `extractive`, `retrieve_limit=16`, `retrieve_scan=2000`, `retrieval_filename_prefix=""`.
Артефакты: `artifacts/classic_ru_100/` (docs, `eval_out/`, `index_stats.json`, скриншоты графа).

## 1. Индекс и граф

| Метрика | Значение |
| --- | ---: |
| Документы active | **134** |
| Чанки (corpus API / PG all) | 9994 |
| Чанки active docs | 7203 |
| Qdrant active collection | `chunks_v1` |
| Points (collection) | 9994 |
| Points covering active docs | 7203 |
| zero_vectors (active docs) | **0** |
| section_path (PG nonempty/total) | 9994/9994 |
| Embeddings model | bge-m3-Q8_0 (dim 1024) |
| Graph topics / themes / works | 14 / 5 / 134 |
| Graph edges_stored (doc-sim) | 286 |
| UI overview (levels) | **19 узлов · 46 связей** (themes/topics canvas) |
| Graph rebuild | noop fingerprint; UI `#graph/overview` отрисован |

### Подписи кластеров (topics)

- Конец: молчанье в душе брега
- Слова, которые не входят в
- Слова: козак, колдун, свитк, царь,
- Слова: княжна, княгин, капитан, пегий,
- Найди в документах: 1) архиерей
- Слова, которые не входят в
- Слова: граф, арап, графин, смотритель,
- Слова: князь, баронесс, альбер, маской,
- Слова: снег, ямщик, лошадь, лошаденка,
- Слова: казак, слепой, комендант, серед,
- Следует учитывать, что: - «доктор»
- Слова: бомбы, бомб, бомб, бомб,
- гайки, грузила, благородие

### Операционные заметки индексации

- Inbox testkit временно убран в `D:\RAG5060\_hold_testkit\…`; 134 `.md` скопированы в inbox, затем догружены 11 пропавших Гоголя через `POST /api/documents` (гонка soft-delete во время folder-import).
- После wipe/переключений active Qdrant был `chunks_bge_m3_Q8_0_1024` (1635 all-zero). Эмбеддинги active-корпуса уже лежали в `chunks_v1` (7203 points, zero=0) → штатно переключили `app_settings.qdrant_active_collection=chunks_v1` (reprocess `where=empty` = nothing_to_do).
- После рестарта API снова всплывал `retrieval_filename_prefix=testkit_` — перед eval сброшен в `""`.
- Имена `Автор — Название.md` **не** разбираются `_parse_filename` (ждёт underscore-pack) → `author_key=none` у всех 134; catalog-фильтр `%_token_%` даёт 0 по авторам.

## 2. Метрики 100 вопросов (`graph_off`)

| Срез | n | source_hit@5 | ret_n=0 | citation_hit | answerable ok | false_refusal | refusal_acc (neg) | latency mean/p50/p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **overall** | 100 | 60.0% | 33 (33.0%) | 12.5% | 5.0% | 82.5% | 95.0% | 3.033 / 1.753 / 10.644 |
| type=`catalog` | 10 | 70.0% | 3 (30.0%) | 0.0% | 0.0% | 100.0% | — | 1.441 / 1.73 / 1.834 |
| type=`fact` | 50 | 66.0% | 10 (20.0%) | 20.0% | 8.0% | 78.0% | — | 4.036 / 1.795 / 12.395 |
| type=`multi_hop` | 12 | 50.0% | 4 (33.3%) | 0.0% | 0.0% | 100.0% | — | 3.366 / 1.913 / 6.77 |
| type=`overview` | 8 | 25.0% | 5 (62.5%) | 0.0% | 0.0% | 62.5% | — | 1.28 / 0.631 / 3.631 |
| type=`parametric_trap` | 10 | — | 10 (100.0%) | — | — | — | 100.0% | 0.592 / 0.579 / 0.742 |
| type=`unanswerable` | 10 | — | 1 (10.0%) | — | — | — | 90.0% | 3.055 / 1.691 / 16.5 |

### Стили `fact`

| style | n | source_hit@5 | ret_n=0 | citation_hit | answerable ok | false_refusal | latency mean/p50/p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| causal | 5 | 60.0% | 1 (20.0%) | 20.0% | 0.0% | 80.0% | 2.783 / 1.757 / 8.072 |
| conversational | 3 | 33.3% | 1 (33.3%) | 0.0% | 0.0% | 100.0% | 3.387 / 1.544 / 8.092 |
| direct | 14 | 71.4% | 4 (28.6%) | 21.4% | 14.3% | 78.6% | 4.46 / 3.663 / 11.412 |
| homonym | 5 | 60.0% | 1 (20.0%) | 20.0% | 0.0% | 60.0% | 5.783 / 1.898 / 16.615 |
| implicit | 18 | 72.2% | 1 (5.6%) | 22.2% | 5.6% | 77.8% | 3.241 / 1.77 / 8.362 |
| number | 3 | 66.7% | 1 (33.3%) | 33.3% | 33.3% | 66.7% | 8.612 / 1.792 / 23.36 |
| quote | 2 | 50.0% | 1 (50.0%) | 0.0% | 0.0% | 100.0% | 1.102 / 1.102 / 1.683 |

### Омонимы (4 пары / style=homonym)

Общий source_hit@5 по homonym-вопросам: **60.0%** (n=5).

| Пара | ids | source_hit@5 |
| --- | --- | ---: |
| Кавказский пленник | CL007 | 0.0% |
| Пророк | CL005, CL013 | 100.0% |
| Узник | CL006, CL014 | 50.0% |

Метель / Пророк / Узник / Кавказский пленник: в QA pack style=`homonym` покрывает Пророк (2), Узник (2), Кавказский пленник (1); Метель уходит в multi_hop/fact без отдельного style-тега.

### Негативы и self-check

- `refusal_acc` negatives: **95.0%** (parametric_trap 100%, unanswerable 90%).
- `extractive_on_negatives`: **0**.
- `selfcheck_or_not_found` / not_found path: **85** / 100.
- Утечки на негативах (не отказ): **1** — см. ниже.

## 3. Разбор промахов

### source_hit@5=0 — 32 вопросов

Распределение первопричин (по `filters_applied` / top docs):

- **missing_work_short_circuit**: 19
- **work_pin:soft**: 6
- **work_pin:title**: 3
- **empty_retrieval_other**: 3
- **author_pin**: 1

| id | type/style | первопричина | gold | retrieved/filters |
| --- | --- | --- | --- | --- |
| CL002 | fact/direct | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Метель.md | ret=[—]; filters=missing_work_short_circuit |
| CL003 | fact/direct | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Пиковая дама.md | ret=[—]; filters=missing_work_short_circuit |
| CL006 | fact/homonym | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Узник.md | ret=[—]; filters=missing_work_short_circuit |
| CL007 | fact/homonym | work_pin mode=title (пин чужого/неверного произведения) | Пушкин — Кавказский пленник.md | ret=[Толстой — Кавказский пленник.md, Толстой — Кавказский пленник.md]; filters=work_pin,work_pin_mode |
| CL009 | fact/causal | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Песнь о вещем Олеге.md | ret=[—]; filters=missing_work_short_circuit |
| CL011 | fact/direct | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Лермонтов — Бэла.md | ret=[—]; filters=missing_work_short_circuit |
| CL018 | fact/quote | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Лермонтов — Бородино.md | ret=[—]; filters=missing_work_short_circuit |
| CL025 | fact/conversational | work_pin mode=soft (пин чужого/неверного произведения) | Толстой — Филипок.md | ret=[Пушкин — Домик в Коломне.md, Пушкин — Домик в Коломне.md]; filters=work_pin,work_pin_mode |
| CL029 | fact/implicit | work_pin mode=title (пин чужого/неверного произведения) | Толстой — Отец Сергий.md | ret=[Толстой — Корней Васильев.md, Толстой — Корней Васильев.md]; filters=work_pin,work_pin_mode |
| CL032 | fact/causal | work_pin mode=soft (пин чужого/неверного произведения) | Чехов — Смерть чиновника.md | ret=[Пушкин — Арап Петра Великого.md, Пушкин — Арап Петра Великого.md]; filters=work_pin,work_pin_mode |
| CL033 | fact/implicit | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Чехов — Каштанка.md | ret=[—]; filters=missing_work_short_circuit |
| CL034 | fact/implicit | work_pin mode=soft (пин чужого/неверного произведения) | Чехов — Каштанка.md | ret=[Толстой — Хозяин и работник.md, Толстой — Хозяин и работник.md]; filters=work_pin,work_pin_mode |
| CL040 | fact/number | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Чехов — Устрица.md | ret=[—]; filters=missing_work_short_circuit |
| CL041 | fact/conversational | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Гоголь — Шинель.md | ret=[—]; filters=missing_work_short_circuit |
| CL043 | fact/implicit | work_pin mode=soft (пин чужого/неверного произведения) | Гоголь — Нос.md | ret=[Гоголь — Повесть о том, как поссорился Иван Иванович с Иваном Никифоровичем.md, Гоголь — Повесть о том, как поссорился Иван Иванович с Иваном Никифоровичем.md]; filters=work_pin,work_pin_mode |
| CL044 | fact/direct | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Гоголь — Вий.md | ret=[—]; filters=missing_work_short_circuit |
| CL049 | fact/implicit | work_pin mode=soft (пин чужого/неверного произведения) | Гоголь — Ночь перед Рождеством.md | ret=[Пушкин — Станционный смотритель.md, Пушкин — Станционный смотритель.md]; filters=work_pin,work_pin_mode |
| CL057 | catalog/catalog | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Лермонтов — Бэла.md, Лермонтов — Максим Максимыч.md… | ret=[—]; filters=missing_work_short_circuit |
| CL058 | catalog/catalog | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Выстрел.md, Пушкин — Метель.md… | ret=[—]; filters=missing_work_short_circuit |
| CL060 | catalog/catalog | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Метель.md, Толстой — Метель.md… | ret=[—]; filters=missing_work_short_circuit |
| CL062 | multi_hop/multi_hop | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Метель.md, Толстой — Метель.md | ret=[—]; filters=missing_work_short_circuit |
| CL065 | multi_hop/multi_hop | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Лермонтов — Бэла.md, Лермонтов — Максим Максимыч.md | ret=[—]; filters=missing_work_short_circuit |
| CL067 | multi_hop/multi_hop | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Гоголь — Шинель.md, Чехов — Хамелеон.md | ret=[—]; filters=missing_work_short_circuit |
| CL069 | multi_hop/multi_hop | author_pin сузил выдачу | Пушкин — Станционный смотритель.md, Чехов — Тоска.md | ret=[Толстой — Метель.md, Толстой — Метель.md]; filters=author_pin,title_pin |
| CL071 | multi_hop/multi_hop | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Лермонтов — Тамань.md, Пушкин — Гробовщик.md | ret=[—]; filters=missing_work_short_circuit |
| CL072 | multi_hop/multi_hop | work_pin mode=soft (пин чужого/неверного произведения) | Гоголь — Шинель.md, Лермонтов — Фаталист.md | ret=[Пушкин — Барышня-крестьянка.md, Пушкин — Барышня-крестьянка.md]; filters=work_pin,work_pin_mode |
| CL073 | overview/overview | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Выстрел.md, Пушкин — Метель.md… | ret=[—]; filters=missing_work_short_circuit |
| CL075 | overview/overview | пустая выдача без short-circuit | Толстой — Чем люди живы.md, Толстой — Много ли человеку земли нужно.md… | ret=[—]; filters=— |
| CL076 | overview/overview | пустая выдача без short-circuit | Чехов — Хамелеон.md, Чехов — Смерть чиновника.md… | ret=[—]; filters=— |
| CL078 | overview/overview | пустая выдача без short-circuit | Пушкин — Сказка о рыбаке и рыбке.md, Пушкин — Сказка о попе и о работнике его Балде.md… | ret=[—]; filters=— |
| CL079 | overview/overview | work_pin mode=title (пин чужого/неверного произведения) | Толстой — Набег.md, Толстой — Севастополь в декабре месяце.md… | ret=[Толстой — Люцерн.md, Толстой — Люцерн.md]; filters=work_pin,work_pin_mode |
| CL080 | overview/overview | missing_work_short_circuit (падеж/цитата в «…» не матчится work_index → поиск не запускается) | Пушкин — Моцарт и Сальери.md, Пушкин — Скупой рыцарь.md… | ret=[—]; filters=missing_work_short_circuit |

### Ложные отказы (answerable → refuse/not_found)

Всего отмечено enrich-ом: **66** (false_refusal overall 82.5%).

Типичные причины:
1. **missing_work_short_circuit** на склонениях («Метели», «Пиковой даме», «Шинели», «Бэле») — nearest title есть, но `missing_work=true`.
2. Retrieval нашёл gold (dense top5), но extractive/`not_found` path не вытащил ответ (строгий cover / маленькая LLM Qwen3-1.7B).
3. Catalog/overview: underscore-фильтр авторов → «0 произведений X» / not_found при живом корпусе.

### Утечки / галлюцинации на негативах

- **CL081** (`unanswerable`): path=`llm` — В тексте говорится, что шинель служила предметом насмешек чиновникам и называлась капотом, но не уточняется её цвет [2] [1]
  - Первопричина: LLM-путь вместо отказа; факт цвета шинели отсутствует в корпусе (unanswerable), модель ответила уклончиво по соседним чанкам.

## 4. Скриншоты графа

- Светлая: `artifacts/classic_ru_100/graph-classic-light.png` (1280×720)
- Тёмная: `artifacts/classic_ru_100/graph-classic-dark.png` (1280×720)

## 5. Вывод

Корпус 134/7203 проиндексирован с `bge-m3`, `zero_vectors=0` на active docs, граф topics=14.
На 100q graph_off: source_hit@5=60.0%, answerable_ok=5.0%, false_refusal=82.5%, refusal_acc_neg=95.0%, latency p50=1.753s.
Главные блокеры качества без правок кода: (1) work_index/missing_work на русских падежах и em-dash именах, (2) catalog author tokens под underscore-pack, (3) extractive not_found при уже правильном top5.

