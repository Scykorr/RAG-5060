# Навыки (skills) — системный контекст

Канон: `docs/SKILLS.md`. Зеркало: `Обучение/docs/SKILLS.md` (вести обе копии по AGENTS.md).

## Зачем файл

Навык — **правило поведения**, которое агент/система обязана применить при триггере.  
Без колонки «Как применить» навык считается черновиком и **нельзя** ссылаться на него как на готовый.

## Контракт записи

| Поле | Смысл |
| --- | --- |
| ID | Стабильный ключ `Snn` |
| Навык | Что делать (норма) |
| Когда | Триггер / контекст |
| Как применить | 1–3 шага, путь в коде, UI или команда — **алгоритм**, не лозунг |
| Доказательство | Тест, артефакт, ERRORS/RESULTS, где видно что навык работает |

**Ритуал:** перед задачей — прочитать релевантные S*; после фикса — обновить «Как применить», если алгоритм изменился; синхронизировать зеркало.

---

| ID | Навык | Когда | Как применить | Доказательство |
| --- | --- | --- | --- | --- |
| S01 | Нормализация кириллицы (`ё→е`, lower, пробелы) | RU extractive / contain | Вызвать `norm_ru` (или эквивалент) на query и gold до сравнения | Тест 1/2 |
| S02 | Индексировать контекст вопроса отдельным TXT | Эталон — span из context | Положить TXT с заголовком/id в inbox → import; не только вопрос | XQuAD / SberQuAD |
| S03 | Extractive prompt: короткая цитата | Числовые/именные ответы | `chat_prompt_mode=extractive`; в prompt — «ответь цитатой из источников» | XQuAD |
| S04 | RuCoS: `@placeholder` → «какое слово вместо пропуска» | Cloze / entity fill | Сформировать query с `@…`; маршрут cloze в chat | Тест 3 |
| S05 | Fail: сначала retrieval, потом generation | Любой fail ответа | Смотреть chunks/prefix в ERRORS; чинить retrieve до LLM | ERRORS.md |
| S06 | Не смешивать обучающий inbox с продовым | Смена корпуса | Разные папки/`obuchenie_testN` vs `classic_ru`; при смене — S21. Подпапки/файлы с префиксом `_` или `.` (напр. `_hold_*`) watcher и import **не** индексируют | harness |
| S07 | Фиксировать sample seed + revision артефактов | Любой eval | Писать seed/rev в `artifacts/<run-id>/` | artifacts/ |
| S08 | Pass/fail порог явно | Eval | Метрика + threshold в `Обучение/docs/RESULTS.md` | RESULTS.md |
| S09 | Deterministic entity fill до LLM | Cloze с эталоном-сущностью | Hard-match entity по chunks; LLM только fallback | Тест 3 |
| S10 | Denylist мета-токенов в entity extract | Enriched training docs | Исключить `документ`, `вопрос`, … из кандидатов | Тест 3 |
| S11 | Filename prefix при ревизии inbox | Изоляция пакета | Имена `classic_*` / `wildlife_*` / `t3r2_*` | harness |
| S12 | `--no-cache` rebuild API после правок chat | Docker CACHED слой | `docker compose build --no-cache api` (или `scripts/rebuild-api.sh`) | docker |
| S13 | Cloze: предложение после `Вопрос:` / `Заполни пропуск:` | Harness RuCoS | Парсер blank берёт строку после маркера | Тест 3 |
| S14 | Entity regex без `\\b` на кириллице | RU NER-lite | Unicode-aware границы, не ASCII `\b` | Тест 3 |
| S15 | Cloze hard-match → все chunks документа | Entity fill без passage | Retrieve full-doc chunks, не только tail | Тест 3 |
| S16 | Разделять body / `@highlight`; highlights слабо | Highlights оффтоп | Ranker: body ≫ highlight weight | Тест 3 |
| S17 | Hints person/geo/org по слотам blank | RuCoS slot typing | Классифицировать blank → фильтр кандидатов | Тест 3 |
| S18 | Quoted boost не ломает person-fill | «Красава» vs ФИО | Boost кавычек только если слот не person | Тест 3 |
| S19 | Offline dry-run cloze до live API | Дешёвая итерация | `debug_cloze.py` на inbox TXT | debug_cloze |
| S20 | WSL: пути с пробелами в кавычках | Shell | Wrapper/`"D:/RAG 5060/..."` | harness |
| S21 | Перед сменой тем: полный reset | Смена/смешение корпусов | UI «Очистить всё…» или `POST …/reset-rag?confirm=true` | UI / admin |
| S22 | Классика: `prefix=classic_` + extractive | Только литература | Chat-eval-config: prefix + `chat_prompt_mode=extractive` | classic_ru |
| S23 | Читать SKILLS/ERRORS/ABILITIES (+ зеркало) | Старт задачи агента | Открыть хвост трёх файлов в `docs/` и `Обучение/docs/` | AGENTS |
| S24 | Корпус ≥500: phrase/term-prefilter | Classic QA | SQL lexical prefilter до LIMIT; не слепой top-N | classic QA |
| S25 | Classic gold: unique 5-gram в «кавычках» | Lexical hit на 500+ | Needle уникален в корпусе; вопрос цитирует needle | attempt19 |
| S26 | Cloze blank: парсить и `Заполни пропуск:` | Wrong q_core | Parser в `chat.py` принимает оба маркера | chat.py |
| S27 | Мультитематика: подпапки + auto prefix | Иначе смешение понятий | Inbox subdirs; `corpus_packs` штампует prefix | corpus_packs |
| S28 | `reset-rag` не трогает skills/errors/abilities | Очистка индекса | Проверить после reset: `docs/*` на месте | admin.py |
| S29 | Python deps только из vendor wheels | Офлайн runtime | Раз: `scripts/vendor-python-wheels.sh`; Dockerfile `--no-index` | Dockerfile |
| S30 | Deny-list `_manifest` / служебных файлов | Чистый корпус | Tombstone/deny при import | N6 |
| S31 | Preview → UI выбор pack → confirm import | Импорт папки | Не писать в индекс до кнопки «Загрузить» | corpus_packs + UI |
| S32 | `import-folder/preview` до import | API import | Preview → затем import с `pack_mode`/`pack_id` | documents.py |
| S33 | Intent: catalog / overview / summarize / extractive / cloze | Произвольные RU вопросы | `query_intent.py`: inventory ≠ fake title; multi-quote → overview soft-pin; thematic «посвящены» ≠ catalog dump → `chat.py` | `test_042p6_*` |
| S34 | Catalog «сколько/названия» из имён файлов | Точный счётчик | Без LLM; `Автор —/–/-` + author_key/genre/homonym/corpus; empty → not_found; filenames в retrieval | chat catalog + p6 |
| S35 | Граф: PG edges + Cytoscape vendor; ACL=tenant | Вкладка «Граф» | `/api/graph*`; UI tab; offline vendor | docs/graph/ |
| S36 | Нулевые Qdrant vectors → lexical + DEGRADED | Graph similarity | `token_jaccard_v1`; не выдавать fake cosine | graph detectors |
| S37 | UI: `http://127.0.0.1:18080` | Логин / лаунчер | `RAG_UI_PORT`; не `:8080` | compose + launcher |
| S38 | Кнопка «Войти» никогда `disabled` | Вход не молчит | Всегда clickable + toast + API status | `apps/web/app.js` |
| S39 | Лаунчер: 3× JSON `status=ok` до браузера | Старт стека | Не ждать Ollama healthy для API ready | launcher |
| S40 | Не rehash bcrypt admin каждый рестарт | Bootstrap | Только drift / first boot / смена в UI | bootstrap.py |
| S41 | Не `window.api = (...a) => api(...a)` | Login / любой api() | `window.api = ragApi` (прямая ссылка) | `app.js` |
| S42 | Publish UI-порта без `127.0.0.1:` в WSL2 | Доступ с Windows | `"${RAG_UI_PORT:-18080}:8080"` | docker-compose |
| S43 | Лаунчер: не `--force-recreate` на каждый start | Порт mid-login | Обычный `up -d`; recreate только вручную | launcher |
| S44 | WSL mirrored + fix stale relay | «Сайт есть / API нет» | `.wslconfig` mirrored; `scripts/fix-wsl-localhost.ps1` | WSL |
| S45 | Pill «локально» ≠ API alive | Диагностика UI | Смотреть индикатор «API ок/нет» | index/app.js |
| S46 | Runtime полностью offline | Чат/login/graph | Compose internal; `OLLAMA_NO_CLOUD=1`; без CDN | compose |
| S47 | Chat send = `POST /api/chat` same origin | Жалоба «нет интернета» | Проверить стек/`RAG5060 start`; Failed to fetch ≠ cloud | app.js |
| S48 | Читать/обновлять обе копии + ROADMAP/progress | Правки качества/логина/чата/WSL | Канон `docs/` + зеркало `Обучение/docs/` | AGENTS |
| S49 | Chat send: health-probe + 1 retry; «Думаю…» | UX отправки | Toast про локальный API, не интернет | app.js |
| S50 | Graph UI: layout/hover/pulse offline | Вкладка графа | `graph.js` + styles; без CDN | graph.js |
| S51 | Знания: skill/ability/error только с apply/replay | Любая новая запись в трёх файлах | Заполнить контракт файла; иначе статус draft | этот файл |
| S52 | UI через Windows-прокси :18080 → docker :28080 | F5 / ERR_CONNECTION_REFUSED | Держать `RAG5060.exe start` (не закрывать окно); docker publish 28080 | launcher/proxy.go |
| S53 | Graph Obsidian-like на Cytoscape (не D3) | Вкладка графа / «сетка» узлов | Hide orphans; size∝degree; BFS depth; click→local; Анализ при 0 рёбер | graph.js |
| S54 | Connectivity index offline + lifecycle | Сборка графа / reset / дозагрузка корпуса | Кэш `tenant+fp+version+params_hash` (**params_hash включает SHA1 `graph_lexicon.json`**); atomic write + `current/<tenant>.json`; lock-файл `graph/locks/<tenant>.lock` (timeout/dead pid); после ingestion `stale=true` → `POST /index/rebuild` или `GRAPH_AUTO_REBUILD=true`; invalidate только свой tenant; report: volume `rag5060_ragdata` | CONNECTIVITY_LIFECYCLE.md; A19 |
| S55 | Connectivity quality 1d/1e | Правки `graph_index` / ложные рёбра / отчёт | 1d gates + 1e: duplicate/contained_in/contains; work-lex dual sig (tfidf∪residual)+burst+mutual/same-author soft kNN+weak; `lex_cross_theme_stems` for cross-author; co_cited filter; strong df≤3; overrides; noop; isolation on canonical | `pytest tests/unit/test_graph_*.py`; report vs `artifacts/20261111-050958-graph-index/` |
| S56 | Multilang connectivity (ru/en) | Техдок/EN корпус / mixed RU+code; не только литература | 1) `graph_lang.detect_language` + `detect_doc_kind` → artifact; 2) lexicon `configs/graph_lexicon.json` nested `{ru,en,shared}`; stem/IDF/lex **per lang** (`layer_d` `lang=` — EN Latin не drop); 3) identifiers RFC/ISO/TLS → `shared_entity` + `cross_lang`; 4) literary (ИО/жанр) только если `literary_rules_enabled`; technical: `edition_of`, tech refers | `pytest tests/unit/test_graph_multilang.py`; fixtures `tests/fixtures/graph_multilang/`; A21 |
| S57 | Themes/topics поверх connectivity index | После rebuild индекса / level API, без UI-вкладки | 1) Louvain stdlib (`graph_louvain`, seed из `configs/graph_topics.json`); lifecycle: id Jaccard≥0.5, incremental ≤20%, reset → `graph/topics/<tenant>.json`; 2) `in_theme` = collection, не смысловая тема; 3) API: `GET /api/graph/overview?view=levels`, `/themes/{id}`, `/topics/{id}`, `/local/{id}`, `/search`, `/nodes/{id}` (+`secondary`); `POST /rebuild?scope=index\|topics\|all`; 4) **признаки кластеризации — S58** (не сырой `work_lex_similar`) | `pytest tests/unit/test_graph_topics.py tests/unit/test_graph_topics_api.py`; A22/A23 |
| S58 | Тематические topic_vectors (не идиолект автора) | Themes «папками автора» / подписи «дескать, нешто» / purity≫0.75 | 1) Векторы: `graph_topic_vectors` — entropy≥`min_author_entropy` у ≥3 авторов (иначе ×0.1), `topic_style_stopwords`+auto-style, ru‑деепричастия, noun boost, leave‑one‑out debias α=`author_debias_alpha`, cap/`topic_vector_top_k`; 2) Граф тем: kNN `topic_knn` (не `work_lex_similar`), `same_author_factor=0.35`, cross‑author quota; 3) Подписи: c‑TF‑IDF только по thematic dict (low‑entropy drop), LLM `qwen3:8b` с timeout/fallback; 4) Ожидания в `configs/graph_topics_expectations.json` (не в коде); отчёт `scripts/graph_topics_report.py` — грузить index из pointer (не `build_index_for_tenant`: `_with_topics` удвоит сборку) | `pytest tests/unit/test_graph_topic_vectors.py tests/unit/test_graph_topics.py`; report `artifacts/20261112-052018-topics/`; A23; E‑topics‑author‑folder |
| S59 | Чистка тематик 2c (proper / weak / labels / cache) | Имена в top‑терминах; короткие тексты «ломают» темы; медленный topics_build/recluster; неверные LLM‑подписи | 1) Proper: `cap_ratio` mid‑cap ≥0.8 **или** dialogue‑heuristic (upperish≥0.9, almost no lower) + person/place entity stems → вес 0 в topic_vectors (shared_entity не трогать); 2) Weak: short/low‑conf → «Без темы» + dissolve >50% weak; снижать conf/−tokens пока unthemed≤10%; 3) Labels: grounded LLM (`label_grounded`, 1 retry, terms fallback) и для themes; быстрый `_thematic_label_terms` без повторного entropy; 4) Cache: `vec_cache/(filter_config_hash)` по (work, content_hash); stage_ms; α/`same_author_factor` не менять | `pytest …topic_vectors/topics` (28); report `artifacts/20261112-064335-topics/` PASS; A24; E‑topics‑proper / labels‑slow |
| S60 | Obsidian Graph UI (sigma+d3, offline) | Вкладка «Граф»; уровни/настройки/look | 1) Vendor: `apps/web/vendor/{graphology,sigma,d3}` — без CDN; 2) Рендер только через `GraphView` (`js/graph/graph-view.js`); семантика узла в `nodeKind`, **не** в sigma `type`; 3) Shell: `graph-app.js` — hash `#graph/overview|theme|topic|local`, крошки, side panel, settings (filters/groups/display/forces) в localStorage per tenant+level; 4) Позиции кэш + `updateData` incremental; reset-rag → `GraphSettings.clearPositions`; 5) API: `overview?view=levels`, themes/topics/local?directions=, search, rebuild; UI strings в `i18n.js` | Report `artifacts/20261112-graph-s3/`; A25; E‑sigma‑node‑type |
| S61 | Доводка тем 2d (homoglyph / inter / unthemed / labels) | OCR `cсказал` в словаре; max_inter «0.009» vs матрица 0.3; «Без темы» внутри религии; склейки «Хирин и пекарь» | 1) `normalize_homoglyphs` в `clean_chunk_for_graph` + tokenize; INDEX_VERSION=17; 2) affinity = cut/min(vol) одна функция для сводки и матрицы; grid theme_resolution {1.0…3.0} с purity-in-band; 3) play-speaker mid-cap + patronymic/cross-work proper; 4) top-level theme `service=unthemed` / API `kind=unthemed`; low-conf → unthemed + secondary (не цель голосования); 5) LLM: 15 terms/5 works/3 snippets, stem-ground, reject «A и B», theme≠topic, fallback 3 terms без «— work»; α/same_author не трогать | `pytest …text_clean/topics`; report `artifacts/20261112-075149-topics/` PASS; A26; E-topics-inter-metric / homoglyph |
| S62 | Graph Obsidian polish 3b (sigma 3) | Вкладка «Граф» после 2d; drag двигает камеру; белая hover-плашка; рёбра на light; клубок edges | 1) Vendor **sigma 3.0.2** + slim d3-force (не sigma 4); 2) hover/arrows через reducers + custom `defaultDrawNodeHover`; 3) размеры √degree, palette, top-k edges, crumb=реальные имена; 4) forceX/Y + topic→theme; **drag**: downNode+moveBody `preventSigmaDefault`, fx/fy, alphaTarget 0.3; 5) settings toggles/↺; 6) `preserveDrawingBuffer` для скринов; hideEdgesOnMove ≥1200; 7) **pinned selection**: click→sel + panel, leave keeps dim, hover overlay, Esc/stage clear, Shift multi, `#…?sel=`, accent ring | Report `artifacts/20261112-graph-s3b/`; A27; E-graph-drag-pan / webgl-screenshot |
| S63 | Grounding после генерации (списки / эхо / суммы) | Массовый `no_grounded_sentences` при верном retrieve; LLM пишет `1`, эхо промпта, «500» vs «пятисот», код закона только в label | 1) `_source_body` хранит label; 2) speech-act не ключ evidence; fee/fine без суммы → отказ; 3) списки/`[n]`/числительные в `sentence_is_grounded`; 4) при prompt-echo брать голову до `user:`/`Вопрос:`, хвост assistant только если голова — мусор; 5) degenerate gen при evidence_ok → `honest_extractive` | `pytest tests/unit/test_answer_guard_part11.py`; `artifacts/part11/PART11_REPORT.md` |
| S64 | Модельный rerank и grounding без утечек | `rerank_mode=model` или ложный `no_grounded_sentences` / мягкий отказ на негативе | 1) `RERANK_URL` или `FASTAGG_URL` + `/v1/rerank` без дубля суффикса; логит выше = лучше; пул ≤32, документ ≤1800 символов; сбой → `heuristic_fallback`; 2) после model/heuristic всегда `diversify_chunks`; 3) инициалы и «4 400» не рвать; короткий числовой факт ≤56 символов при подтверждённом числе; 4) мягкий отказ: источник + отрицание в любом порядке; who-вопрос не засчитывает одиночный топоним после локативного предлога | `pytest tests/unit/test_part13_rerank_and_guard.py`; smoke `artifacts/part13/precheck/rerank_smoke.json` |
| S65 | Безопасный auto-reprocess, filename payload, предмет показателя, citations round 2 | Моргание embedding запускает полный reprocess и меняет `qdrant_active_collection`; upsert без `original_name`; числовой ответ про чужой показатель того же документа; round 2 оставляет `1\n\n` и citations с `document=null` | 1) False→True: если активная коллекция есть, не пуста, модель/dim совпадают и pending=0 — skip; только pending/empty → `where=pending` в текущую коллекцию, указатель не переключать; сбой inspect не считать пустым индексом; 2) каждый upsert пишет `chunk_payload_filename_fields` и `ensure_filename_payload_index`; 3) вопрос «сколько составляет / какой размер / каков срок / какова сумма» — основной предметный якорь должен быть в процитированных чанках, иначе `measure_subject_mismatch`; 4) снять ведущий номер шага; citations собирать через `citations_from_packed_chunks` и отдавать только resolved | `pytest tests/unit/test_part14_reprocess_and_guard.py`; `artifacts/part14/PART14_REPORT.md` |

---

## Быстрый индекс по теме

| Тема | Skills |
| --- | --- |
| Retrieval / classic QA | S01, S03, S05, S22, S24, S25 |
| Cloze / RuCoS | S04, S09–S19, S26 |
| Корпус / prefix / reset | S06, S11, S21, S27, S28, S30–S32, S54 |
| Intent / catalog | S33, S34 |
| Grounding / answer_guard | S63, S64, S65 |
| Login / WSL / UI port | S37–S45, S47, S49, S52 |
| Graph Explorer | S50, S53, S54, S55, S56, S57, S58, S59, S60, S62 |
| Offline / deps | S29, S46, S54 |
| Graph | S35, S36, S50, S54, S55, S56, S57, S58, S59, S60, S62 |
| Ритуал агента | S23, S48, S51 |
