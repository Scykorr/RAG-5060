"""Synthesize eval items from local chunks via fastagg LLM adapter (offline, no cloud)."""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from typing import Any

from sqlalchemy.orm import Session

from apps.api.models import Chunk, Document, EvalItem, EvalSet

_PROGRESS: dict[str, Any] = {
    "status": "idle",
    "docs_done": 0,
    "docs_total": 0,
    "added": 0,
    "errors": [],
    "updated_at": None,
}
_PROG_LOCK = threading.Lock()


def get_synth_progress() -> dict[str, Any]:
    with _PROG_LOCK:
        return dict(_PROGRESS)


def _set_progress(**kwargs: Any) -> None:
    with _PROG_LOCK:
        _PROGRESS.update(kwargs)
        _PROGRESS["updated_at"] = time.time()


def _ensure_set(db: Session, tenant_id: uuid.UUID) -> EvalSet:
    row = (
        db.query(EvalSet)
        .filter(EvalSet.tenant_id == tenant_id, EvalSet.name == "default")
        .order_by(EvalSet.created_at.desc())
        .first()
    )
    if row:
        return row
    row = EvalSet(tenant_id=tenant_id, name="default")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _docs_without_eval(db: Session, tenant_id: uuid.UUID, limit: int) -> list[uuid.UUID]:
    have = {
        r[0]
        for r in db.query(EvalItem.document_id)
        .filter(EvalItem.tenant_id == tenant_id, EvalItem.document_id.is_not(None))
        .distinct()
        .all()
        if r[0]
    }
    docs = (
        db.query(Document.id)
        .filter(
            Document.tenant_id == tenant_id,
            Document.deleted_at.is_(None),
            Document.status != "deleted",
            Document.active_version_id.is_not(None),
        )
        .order_by(Document.created_at.desc())
        .limit(max(limit * 3, 120))
        .all()
    )
    out: list[uuid.UUID] = []
    for (did,) in docs:
        if did not in have:
            out.append(did)
        if len(out) >= limit:
            break
    return out


def _parse_qa(raw: str, passage: str) -> tuple[str, str] | None:
    text = (raw or "").strip()
    try:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            obj = json.loads(m.group(0))
            q = str(obj.get("question") or "").strip()
            a = str(obj.get("answer") or "").strip()
            if q and a and a.lower() in passage.lower():
                return q, a
            if q and a and len(a) <= 120:
                if a[:20].lower() in passage.lower() or any(
                    tok in passage.lower() for tok in a.lower().split() if len(tok) > 4
                ):
                    return q, a
    except Exception:  # noqa: BLE001
        pass
    qm = re.search(r"(?:question|вопрос)\s*[:：]\s*(.+)", text, re.I)
    am = re.search(r"(?:answer|ответ)\s*[:：]\s*(.+)", text, re.I)
    if qm and am:
        q, a = qm.group(1).strip(), am.group(1).strip()
        if q and a:
            return q, a
    return None


def _generate_local(prompt: str, model: str) -> str:
    """Prefer fastagg chat-format adapter; fall back to ollama helper."""
    try:
        from apps.api.services.llm_adapter import generate_rag

        # Minimal single-turn via adapter: empty sources → still hits generate path.
        out = generate_rag(question=prompt, numbered_sources=[], model=model, think=False)
        return (out.get("text") or "") if isinstance(out, dict) else str(out or "")
    except Exception:  # noqa: BLE001
        pass
    try:
        from apps.api.services import ollama as ollama_svc

        return ollama_svc.generate(prompt, model, think=False) or ""
    except Exception:  # noqa: BLE001
        return ""


def remove_eval_for_document(db: Session, tenant_id: uuid.UUID, document_id: uuid.UUID) -> int:
    n = (
        db.query(EvalItem)
        .filter(EvalItem.tenant_id == tenant_id, EvalItem.document_id == document_id)
        .delete(synchronize_session=False)
    )
    db.commit()
    return int(n or 0)


def resynthesize_document(
    db: Session,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    per_doc: int = 1,
) -> dict[str, Any]:
    remove_eval_for_document(db, tenant_id, document_id)
    return synthesize_for_new_docs(
        db, tenant_id, limit=1, per_doc=per_doc, only_doc_ids=[document_id]
    )


def synthesize_for_new_docs(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    limit: int = 40,
    per_doc: int = 1,
    only_doc_ids: list[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """Create auto calibration items for docs that lack eval coverage (idempotent)."""
    eset = _ensure_set(db, tenant_id)
    from apps.api.services.live_model import live_llm_model_ref

    model = live_llm_model_ref(fallback="qwen3:8b")
    if only_doc_ids:
        doc_ids = list(only_doc_ids)[:limit]
    else:
        doc_ids = _docs_without_eval(db, tenant_id, limit)
    _set_progress(
        status="running",
        docs_done=0,
        docs_total=len(doc_ids),
        added=0,
        errors=[],
    )
    added = 0
    errors: list[str] = []
    for i, did in enumerate(doc_ids):
        # Skip if already has auto/synthetic items (idempotent)
        exists = (
            db.query(EvalItem.id)
            .filter(
                EvalItem.tenant_id == tenant_id,
                EvalItem.document_id == did,
                EvalItem.method.in_(("auto", "synthetic")),
            )
            .first()
        )
        if exists and not only_doc_ids:
            _set_progress(docs_done=i + 1)
            continue
        chunks = (
            db.query(Chunk)
            .filter(Chunk.tenant_id == tenant_id, Chunk.document_id == did)
            .order_by(Chunk.ordinal)
            .limit(3)
            .all()
        )
        if not chunks:
            _set_progress(docs_done=i + 1)
            continue
        passage = "\n".join(c.text for c in chunks)[:2500]
        prompt = (
            "Ты работаешь строго локально. По фрагменту документа составь ОДИН короткий фактический "
            "вопрос и короткий ответ ТОЛЬКО цитатой из фрагмента. "
            'Верни JSON: {"question":"...","answer":"..."}.\n\n'
            f"Фрагмент:\n{passage}"
        )
        try:
            raw = _generate_local(prompt, model)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{did}: {type(exc).__name__}")
            _set_progress(docs_done=i + 1, errors=errors[-8:])
            continue
        parsed = _parse_qa(raw or "", passage)
        if not parsed:
            sent = re.split(r"(?<=[.!?])\s+", passage.strip())
            a = (sent[0] if sent else passage[:80]).strip()[:120]
            if len(a) < 8:
                _set_progress(docs_done=i + 1)
                continue
            q = "Что сказано в начале фрагмента?"
            parsed = (q, a)
        q, a = parsed
        for _ in range(max(1, per_doc)):
            db.add(
                EvalItem(
                    tenant_id=tenant_id,
                    eval_set_id=eset.id,
                    question=q,
                    gold_answers=[a],
                    document_id=did,
                    split="calibration",
                    method="auto",
                )
            )
            added += 1
        db.commit()
        _set_progress(docs_done=i + 1, added=added, errors=errors[-8:])
        if added >= limit * per_doc:
            break
    _set_progress(status="done", added=added, errors=errors[-8:])
    return {
        "added": added,
        "docs_considered": len(doc_ids),
        "eval_set_id": str(eset.id),
        "errors": errors[:5],
        "method": "auto",
        "offline": True,
        "progress": get_synth_progress(),
    }


def empty_template_json() -> list[dict[str, str]]:
    return [
        {
            "вопрос": "",
            "ожидаемый ответ": "",
            "документ": "",
        }
    ]


def empty_template_csv() -> str:
    return "вопрос,ожидаемый ответ,документ\n"


def import_template_rows(
    db: Session,
    tenant_id: uuid.UUID,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Import manual rows (columns вопрос / ожидаемый ответ / документ)."""
    from apps.api.services import quality_loop as qloop

    items = []
    for r in rows:
        q = (r.get("вопрос") or r.get("question") or "").strip()
        a = (r.get("ожидаемый ответ") or r.get("answer") or r.get("gold") or "").strip()
        doc = (r.get("документ") or r.get("document") or r.get("document_id") or "").strip()
        if not q or not a:
            continue
        it: dict[str, Any] = {
            "question": q,
            "gold_answers": [a],
            "method": "import",
            "split": "calibration",
        }
        if doc:
            try:
                it["document_id"] = str(uuid.UUID(doc))
            except Exception:  # noqa: BLE001
                # match by filename contains
                drow = (
                    db.query(Document)
                    .filter(
                        Document.tenant_id == tenant_id,
                        Document.deleted_at.is_(None),
                        Document.original_filename.ilike(f"%{doc}%"),
                    )
                    .first()
                )
                if drow:
                    it["document_id"] = str(drow.id)
        items.append(it)
    return qloop.import_eval_items(db, tenant_id, items, replace=False)
