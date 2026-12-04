"""Q1: LLM entity/relation extraction + embedding-aware merge (no hardcoded entity dict)."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from sqlalchemy.orm import Session

from apps.api.models import Chunk, DocumentVersion


def _merge_threshold() -> float:
    try:
        from apps.api.settings import get_settings

        return float(getattr(get_settings(), "entity_merge_threshold", 0.86) or 0.86)
    except Exception:  # noqa: BLE001
        return 0.86


def extract_entities_from_chunks(
    texts: list[str],
    *,
    model: str | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """
    Chat-format LLM extract → [{name, type, quote}].
    On failure returns []. No hardcoded author/work dictionaries (P5).
    """
    blob = "\n---\n".join((t or "")[:600] for t in texts[:6] if (t or "").strip())
    if not blob.strip():
        return []
    prompt = (
        "Извлеки до "
        f"{limit} именованных сущностей и связей из фрагментов. "
        "Без выдумок. Верни JSON-массив объектов "
        '{"name":"...","type":"person|place|org|work|other","quote":"краткой цитатой","related":["..."]}.\n\n'
        f"Фрагменты:\n{blob[:3500]}"
    )
    try:
        from apps.api.services.llm_adapter import generate_rag

        raw = generate_rag(question=prompt, numbered_sources=[], model=model, think=False)
        text = (raw.get("text") or "") if isinstance(raw, dict) else str(raw or "")
        m = re.search(r"\[[\s\S]*\]", text)
        if not m:
            return []
        arr = json.loads(m.group(0))
        out: list[dict[str, Any]] = []
        for it in arr or []:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or "").strip()
            if len(name) < 2:
                continue
            out.append(
                {
                    "name": name[:120],
                    "type": str(it.get("type") or "other")[:32],
                    "quote": str(it.get("quote") or "")[:240],
                    "related": [str(x)[:120] for x in (it.get("related") or []) if str(x).strip()][:5],
                }
            )
            if len(out) >= limit:
                break
        return out
    except Exception:  # noqa: BLE001
        return []


def _embed_texts(texts: list[str]) -> list[list[float]] | None:
    try:
        from apps.api.services.capabilities import discover as cap_disc
        from apps.api.services import embeddings as emb_svc

        # Prefer existing embedding helper if present
        if hasattr(emb_svc, "embed_texts"):
            return emb_svc.embed_texts(texts)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass
    try:
        from apps.api.services.llm_adapter import embed as llm_embed  # type: ignore

        return llm_embed(texts)
    except Exception:  # noqa: BLE001
        return None


def _cos(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return float(dot / (na * nb))


def merge_entities(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge near-duplicates by normalized name and optional embedding similarity."""
    if not entities:
        return []
    thr = _merge_threshold()
    names = [e["name"] for e in entities]
    vecs = _embed_texts(names)
    merged: list[dict[str, Any]] = []
    used = [False] * len(entities)

    def _norm(s: str) -> str:
        return re.sub(r"\s+", " ", (s or "").strip().lower())

    for i, e in enumerate(entities):
        if used[i]:
            continue
        group = [e]
        used[i] = True
        for j in range(i + 1, len(entities)):
            if used[j]:
                continue
            same_text = _norm(e["name"]) == _norm(entities[j]["name"])
            sim = 0.0
            if (
                isinstance(vecs, list)
                and i < len(vecs)
                and j < len(vecs)
                and isinstance(vecs[i], (list, tuple))
                and isinstance(vecs[j], (list, tuple))
            ):
                sim = _cos(list(vecs[i]), list(vecs[j]))
            if same_text or sim >= thr:
                group.append(entities[j])
                used[j] = True
        # canonical = longest name
        canon = max(group, key=lambda x: len(x.get("name") or ""))
        related: list[str] = []
        quotes: list[str] = []
        for g in group:
            related.extend(g.get("related") or [])
            if g.get("quote"):
                quotes.append(g["quote"])
        canon = dict(canon)
        canon["related"] = list(dict.fromkeys(related))[:8]
        canon["quotes"] = quotes[:3]
        canon["merged_from"] = len(group)
        merged.append(canon)
    return merged


def build_entity_overlay_for_document(
    db: Session,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    model: str | None = None,
) -> dict[str, Any]:
    """Extract entities for one document; return nodes/edges with provenance quotes."""
    chunks = (
        db.query(Chunk)
        .filter(Chunk.tenant_id == tenant_id, Chunk.document_id == document_id)
        .order_by(Chunk.ordinal.asc())
        .limit(8)
        .all()
    )
    if not chunks:
        return {"nodes": [], "edges": [], "document_id": str(document_id)}
    raw = extract_entities_from_chunks([c.text or "" for c in chunks], model=model)
    if not raw:
        # Heuristic fallback when LLM returns empty (still no hardcoded author/work dict).
        try:
            from apps.api.services.text_entities import extract_entity_candidates

            cands = extract_entity_candidates([c.text or "" for c in chunks], limit=12)
            raw = []
            for name in cands:
                quote = ""
                for c in chunks:
                    if name.lower() in (c.text or "").lower():
                        quote = (c.text or "")[:180]
                        break
                raw.append({"name": name, "type": "other", "quote": quote, "related": []})
        except Exception:  # noqa: BLE001
            raw = []
    ents = merge_entities(raw)
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    ver = chunks[0].version_id
    for e in ents:
        nid = f"entity:{_slug(e['name'])}"
        nodes.append(
            {
                "id": nid,
                "label": e["name"],
                "type": "entity",
                "entity_type": e.get("type"),
                "provenance": {
                    "document_id": str(document_id),
                    "version_id": str(ver),
                    "chunk_id": str(chunks[0].id),
                    "quote": (e.get("quote") or (e.get("quotes") or [""])[0] or "")[:240],
                    "page": chunks[0].page_start,
                },
            }
        )
        edges.append(
            {
                "id": f"mentions:{document_id}:{nid}",
                "source": str(document_id),
                "target": nid,
                "type": "mentions_entity",
                "weight": 1.0,
                "provenance": {
                    "document_id": str(document_id),
                    "version_id": str(ver),
                    "chunk_id": str(chunks[0].id),
                    "quote": (e.get("quote") or "")[:240],
                    "method": "llm_extract",
                },
            }
        )
        for rel in e.get("related") or []:
            rid = f"entity:{_slug(rel)}"
            edges.append(
                {
                    "id": f"rel:{nid}:{rid}",
                    "source": nid,
                    "target": rid,
                    "type": "entity_related",
                    "weight": 0.5,
                    "provenance": {
                        "document_id": str(document_id),
                        "version_id": str(ver),
                        "chunk_id": str(chunks[0].id),
                        "quote": (e.get("quote") or "")[:240],
                        "method": "llm_extract",
                    },
                }
            )
    return {"nodes": nodes, "edges": edges, "document_id": str(document_id), "count": len(ents)}


def _slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Zа-яА-ЯёЁ0-9]+", "_", (name or "").strip().lower())
    return s.strip("_")[:80] or "x"
