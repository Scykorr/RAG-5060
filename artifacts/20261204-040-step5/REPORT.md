# 0.4.0 step 5 — Q10/F1 + Setup + R1–R4/F5

**Repo:** `D:/RAG 5060` · `feature/document-graph`  
**Setup:** `dist/installer/RAG5060-Setup-0.4.0.exe`  
**SHA256:** `4107751a9f8bbc0a0aafca345e437af9c3957ffda359a884dc7d011c447d3bde`

## Приёмка

| Пункт | Статус | Доказательство |
| --- | --- | --- |
| Q10 живой RU | **passed** | `llm_adapter._system_prompt(intent=…)`; `q10-catalog.json` |
| F1 кликабельные источники | **passed** (код+API) | `app.js` cite-link + modal; `GET /documents/{id}/chunks/{chunk_id}` → `chunk-preview.json` |
| F2/F4/F6 | **не сделано → 0.4.1** | опционально |
| Версия | **passed** | `VERSION`/`release.json` = 0.4.0 |
| Сборка Setup | **passed** | Setup.exe + SHA256; локальный образ `ghcr.io/scykorr/rag-5060-api:0.4.0` |
| R1 test3 clean | **passed** | `D:\RAG5060-test3` `:28083`, exit 0, admin/admin, health 0.4.0 |
| R1 live upgrade | **partial / failed (password)** | Setup exit 0; health → 0.4.0 после recreate image; **пароль в БД стал admin** (rag.env 24-char не принят); документы на месте. Backup: см. `live-backup-path.txt` |
| R2 self-update | **not_run** | нужен опубликованный релиз/GHCR |
| R3 fastagg | **passed** | test3 roles llm/emb/reranker available (`r3-test3-roles.json`) |
| R4 offline | **passed** (безопасный) | `r4-rag-env-urls.txt` — только local/fastagg; сеть хоста не отключалась |
| F5 quality ≥ baseline | **passed** (floor) | score **0.0** = baseline 0.0 (`f5-step5.json`) |
| Git | коммит step5 | без push/тегов |

## Готовность к выпуску 0.4.0

| Условие | Статус |
| --- | --- |
| R1 clean path | passed (локальный Setup) |
| R1 live upgrade password preserve | **failed** — нужен фикс bootstrap на upgrade |
| R1 GHCR/GitHub Releases path | **not_run** |
| R2 | **not_run** |
| R3 | passed |
| R4 | passed (local-only URLs) |
| F5 | floor 0.0 ≥ baseline — **релиз по качеству не предлагать как улучшение**, только как фичи 0.4.0 |

### Команды для Anton (cmd, только после явного решения)

```
cd /d "D:\RAG 5060"
git tag v0.4.0
git push origin feature/document-graph
git push origin v0.4.0
```

Публикация GHCR / GitHub Release — отдельно, по решению Anton. **Сейчас агент не пушит и не тегает.**

## Открытые дефекты

1. Upgrade перезаписывает `admin-password.txt` и, похоже, bootstrap-ит БД на `admin` вместо сохранения хеша из rag.env (R1 live).
2. Setup после установки не всегда поднимает образ `:0.4.0` как running tag `rag5060-api:latest` — потребовался ручной `docker tag` + recreate.
3. Первый `/SILENT` через Test-GFix с `/LOG=...` в путь с пробелом упал за 5с; повтор без проблем с quoting — ok.
