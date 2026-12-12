# SUMMARY UI-06 — laptop layout, themes, graph labels

**Branch:** `0.4.2-quality-laptop`  
**Commits:**
- `7dc798a` — `0.4.2-ui06: responsive laptop layout, light theme fixes, and graph label polish`
- `9bdc0a5` — `0.4.2-ui06: clearer graph label plates and tighter graph page chrome`
- `46246a7` — `0.4.2-ui06: add SUMMARY_UI06 with laptop theme and graph polish notes`
- `c955c29` — `0.4.2-ui06: sidebar SVG icons and 720p graph viewport fit`

**Stand:** `D:\RAG5060` (`http://127.0.0.1:28080`, compose `rag5060`)  
**Rollback image tag:** `ghcr.io/scykorr/rag-5060-api:pre_ui06`  
**Deploy:** robocopy `apps/web` (+ `graph_topic_labels.py`) without `/MIR`; `api` rebuilt; nginx bind-mount serves static UI.

## 1. Адаптив (ноутбуки / узкие экраны)

- Сворачиваемая боковая панель (~64 px rail) с `localStorage` (`rag5060.ui.sidebarCollapsed`); на `≤1280px` по умолчанию компактный режим; на `≤980px` — drawer.
- Компактная шапка; баннер пароля по умолчанию однострочный и закрываемый на сессию (`sessionStorage`).
- Панель «Глубина» на локальном графе сворачиваемая; zoom `+/-` и «вписать» сохранены.
- Таблицы документов: `table-scroll` + ellipsis/`title`; чат: `overflow-wrap: anywhere`; модалки/тосты ограничены viewport; `overflow-x` убран с shell.

## 2. Светлая / тёмная тема

- Глобальный переключатель темы в шапке + на графе; `data-theme` + `localStorage`.
- Иконки графа (`←`, тема, `↻`, ⚙) — `graph-icon-btn` на CSS-переменных (контраст в light).
- Полотно графа: светлый/тёмный `--graph-bg`, узлы/рёбра/подписи перерисовываются без reload (`setDisplay`).
- Усилен контраст muted/pill/banner в light; body-фон для light отдельный.

## 3. Графика графа и подписи

- Backend: `dedupe_wordforms` / `wordform_stem_key` в `graph_topic_labels.py` + unit-тест `tests/unit/test_graph_topic_label_dedupe.py`.
- Frontend страховка: `apps/web/js/graph/label-utils.js` + polish при нормализации узлов.
- Collision avoidance + LOD по zoom; pill/halo подписи с обводкой; `devicePixelRatio` + `ResizeObserver` на контейнере.

## Проверки

| Check | Result |
| --- | --- |
| `pytest tests/unit` | **292 passed** (0 failed) |
| Frontend npm | нет `package.json` у `apps/web` (статика nginx) |
| `/api/health` | `status=ok`, `ready=true` |
| Индекс | **117 docs / 1635 chunks** (без `reset-rag`) |
| Docker health label | иногда `unhealthy` из‑за timeout 5s у internal curl; внешний `/api/health` через nginx — OK |

## Скриншоты (`1280×720`)

| Файл | Содержание |
| --- | --- |
| `artifacts/ui06/graph-dark-1280x720.png` | Граф, тёмная тема (раньше) |
| `artifacts/ui06/graph-light-1280x720.png` | Граф, светлая тема (раньше) |
| `artifacts/ui06/chat-dark-1280x720.png` | Чат, тёмная тема |
| `artifacts/ui06/chat-light-1280x720.png` | Чат, светлая тема |
| `artifacts/ui06/sidebar-expanded-dark-1280x720.png` | Граф + развёрнутый сайдбар (SVG), dark |
| `artifacts/ui06/sidebar-collapsed-dark-1280x720.png` | Граф + rail SVG, dark; `scrollHeight=720` |
| `artifacts/ui06/sidebar-expanded-light-1280x720.png` | Граф + развёрнутый сайдбар (SVG), light |
| `artifacts/ui06/sidebar-collapsed-light-1280x720.png` | Граф + rail SVG, light |
| `artifacts/ui06/graph-fit-dark-1280x720.png` | Контроль влезания графа 720p, dark |
| `artifacts/ui06/graph-fit-light-1280x720.png` | Контроль влезания графа 720p, light |

## Затронутые пути

- `apps/web/{index.html,styles.css,app.js,js/graph/*}`
- `apps/api/services/graph_topic_labels.py`
- `tests/unit/test_graph_topic_label_dedupe.py`
