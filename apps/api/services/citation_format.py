"""Universal citation formatting + quote verification (no migrations)."""

from __future__ import annotations

import re
from typing import Any


def _norm(s: str) -> str:
    t = (s or "").lower().replace("ё", "е")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def normalize_page(page: Any) -> int | None:
    """Safe page for API/eval: int or None (never raises; garbage → None)."""
    if page is None or page is False:
        return None
    if isinstance(page, bool):
        return None
    if isinstance(page, int):
        return page if page > 0 else None
    if isinstance(page, float):
        if page != page:  # NaN
            return None
        i = int(page)
        return i if i > 0 else None
    s = str(page).strip()
    if not s or s.lower() in {"none", "null", "nan", ""}:
        return None
    m = re.match(r"^(\d+)", s)
    if not m:
        return None
    try:
        i = int(m.group(1))
    except ValueError:
        return None
    return i if i > 0 else None


def section_from_chunk(ch: Any) -> str:
    """Uniform section string from chunk meta / section_path (empty if unknown)."""
    meta = getattr(ch, "metadata_json", None) or {}
    if isinstance(meta, dict):
        sec = meta.get("section") or meta.get("heading") or meta.get("title") or ""
        if sec:
            return str(sec)
    sp = getattr(ch, "section_path", None) or []
    if isinstance(sp, list) and sp:
        return " > ".join(str(x) for x in sp if x)
    if isinstance(sp, str) and sp.strip():
        return sp.strip()
    return ""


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
    sec = (section or "").strip() if isinstance(section, str) else (str(section) if section else "")
    page_n = normalize_page(page)
    return {
        "document": document,
        "document_id": document_id,
        "version_id": version_id,
        "chunk_id": chunk_id,
        "section": sec,
        "page": page_n,
        "quote": q[:200] if q else "",
        "quote_verified": verified,
        "label": format_citation_label(
            document=document or "—",
            section=sec or None,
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
        out.append(
            {
                "rank": i,
                "document": name_by_ver.get(getattr(ch, "version_id", None)) or str(getattr(ch, "document_id", "")),
                "section": section_from_chunk(ch),
                "chunk_id": str(getattr(ch, "id", "")),
                "page": normalize_page(getattr(ch, "page_start", None)),
                "score": meta.get("score") if isinstance(meta, dict) else None,
                "text": text,
                "truncated": truncated,
                "stage": stage,
            }
        )
    return out
