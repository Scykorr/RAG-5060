"""Universal citation formatting + quote verification (no migrations)."""

from __future__ import annotations

import re
from typing import Any


def _norm(s: str) -> str:
    t = (s or "").lower().replace("ё", "е")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def verify_quote(quote: str, source_text: str) -> bool:
    q = _norm(quote)
    if len(q) < 8:
        return False
    return q in _norm(source_text)


def format_citation_label(
    *,
    document: str,
    section: str | None,
    quote: str | None,
    quote_verified: bool | None = None,
) -> str:
    parts = [f"Документ: {document or '—'}"]
    if section:
        parts.append(f"Раздел: {section}")
    if quote:
        q = quote.strip()
        if len(q) > 200:
            q = q[:197] + "…"
        mark = "" if quote_verified is not False else " ⚠"
        parts.append(f"«{q}»{mark}")
    return "[" + " · ".join(parts) + "]"


def build_citation_entry(
    *,
    document: str,
    section: str | None,
    quote: str | None,
    source_text: str,
    chunk_id: str | None = None,
    document_id: str | None = None,
    page: Any = None,
    version_id: str | None = None,
) -> dict[str, Any]:
    q = (quote or "").strip()
    if not q and source_text:
        q = re.sub(r"\s+", " ", source_text).strip()[:180]
    verified = verify_quote(q, source_text) if q else False
    return {
        "document": document,
        "document_id": document_id,
        "version_id": version_id,
        "chunk_id": chunk_id,
        "section": section or "",
        "page": page,
        "quote": q[:200] if q else "",
        "quote_verified": verified,
        "label": format_citation_label(
            document=document or "—",
            section=section or None,
            quote=q or None,
            quote_verified=verified,
        ),
    }


def retrieved_top5(chunks: list[Any], *, name_by_ver: dict[Any, str] | None = None, stage: str = "reranked") -> list[dict[str, Any]]:
    """First 5 chunks in generation order."""

    name_by_ver = name_by_ver or {}
    out: list[dict[str, Any]] = []
    for i, ch in enumerate((chunks or [])[:5], start=1):
        text = (getattr(ch, "text", None) or "")[:500]
        truncated = len(getattr(ch, "text", None) or "") > 500
        meta = getattr(ch, "metadata_json", None) or {}
        section = meta.get("section") or meta.get("heading") or meta.get("title") or ""
        if not section:
            sp = getattr(ch, "section_path", None) or []
            if isinstance(sp, list) and sp:
                section = " > ".join(str(x) for x in sp if x)
        out.append(
            {
                "rank": i,
                "document": name_by_ver.get(getattr(ch, "version_id", None)) or str(getattr(ch, "document_id", "")),
                "section": section,
                "chunk_id": str(getattr(ch, "id", "")),
                "score": meta.get("score"),
                "text": text,
                "truncated": truncated,
                "stage": stage,
            }
        )
    return out
