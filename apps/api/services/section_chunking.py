"""Section-aware chunking + contextual index headers (schema section_ctx_v1).

Display/citation text stays clean; embeddings/lexical index use a short
«document · section» prefix. No corpus-specific heuristics.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# Bump when index_text shape changes; reprocess scope=rechunk applies it.
SECTION_CTX_SCHEMA = "section_ctx_v1"

_ATX_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SETEXT_H1 = re.compile(r"^=+\s*$")
_SETEXT_H2 = re.compile(r"^-+\s*$")
_NUMBERED = re.compile(
    r"^(?:"
    r"(?:\d+(?:\.\d+){0,3}\.?)\s+"
    r"|(?:Глава|Раздел|Статья|Chapter|Section|Article)\s+[\wIVXLC.\-]+\.?\s*"
    r")(.+)$",
    re.IGNORECASE,
)
_UPPER_HEADING = re.compile(r"^[A-ZА-ЯЁ0-9][A-ZА-ЯЁ0-9\s\-,:;«»\"'.]{2,80}$")


def document_title_from_name(name: str | None) -> str:
    """Human title from filename (no extension); empty → «Документ»."""
    if not name:
        return "Документ"
    stem = Path(name).stem.strip() or "Документ"
    # Drop common pack prefixes like prefix_topic__Title
    if "__" in stem:
        stem = stem.split("__", 1)[-1].strip() or stem
    return stem.replace("_", " ").strip() or "Документ"


def section_label(path: list[str] | None) -> str:
    if not path:
        return ""
    return " > ".join(p for p in path if p)


def build_index_text(*, document_title: str, section: str, body: str) -> str:
    """Text for embed + lexical index. Body alone if no structure."""
    body = (body or "").strip()
    head_parts = [p for p in [(document_title or "").strip(), (section or "").strip()] if p]
    if not head_parts:
        return body
    header = " · ".join(head_parts)
    if not body:
        return header
    # Keep header short so total stays under embeder 512-tok budget with body.
    if len(header) > 180:
        header = header[:177] + "…"
    return f"{header}\n{body}"


def _is_txt_heading(line: str, *, next_blank: bool = False, next_long: bool = False) -> bool:
    """Conservative .txt heading cues (numbered / ALL CAPS / Chapter…)."""
    _ = next_blank, next_long
    s = (line or "").strip()
    if not s or len(s) > 120:
        return False
    if _NUMBERED.match(s):
        return True
    letters = [c for c in s if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and len(letters) >= 3 and _UPPER_HEADING.match(s):
        return True
    return False


def _iter_structured_blocks(text: str) -> list[tuple[list[str], str, int | None]]:
    """Yield (section_path, block_text, page) preserving order."""
    lines = (text or "").splitlines()
    path: list[str] = []
    buf: list[str] = []
    page: int | None = None
    out: list[tuple[list[str], str, int | None]] = []

    def flush() -> None:
        nonlocal buf
        body = "\n".join(buf).strip()
        if body:
            out.append((list(path), body, page))
        buf = []

    i = 0
    while i < len(lines):
        raw = lines[i]
        page_m = re.match(r"\[\[page:(\d+)\]\]\s*(.*)$", raw.strip())
        if page_m:
            flush()
            page = int(page_m.group(1))
            rest = page_m.group(2)
            if rest:
                lines[i] = rest
            else:
                i += 1
                continue

        s = raw.strip()
        atx = _ATX_HEADING.match(s)
        if atx:
            flush()
            level = len(atx.group(1))
            title = atx.group(2).strip()
            path = path[: level - 1] + [title]
            i += 1
            continue

        # Setext: previous non-empty line is heading
        if i + 1 < len(lines) and buf:
            nxt = lines[i + 1].strip()
            if (_SETEXT_H1.match(nxt) or _SETEXT_H2.match(nxt)) and s and not s.startswith("#"):
                # Current line is heading; undo if it was already in buf
                flush()
                level = 1 if _SETEXT_H1.match(nxt) else 2
                path = path[: level - 1] + [s]
                i += 2
                continue

        if s and _is_txt_heading(s):
            flush()
            path = [s]
            i += 1
            continue

        buf.append(raw)
        i += 1

    flush()
    return out


def chunk_text_with_sections(
    text: str,
    *,
    document_name: str | None = None,
    target_chars: int | None = None,
    overlap: int = 200,
) -> list[dict[str, Any]]:
    """Split text into chunks with section_path / section / index_text / text."""
    if target_chars is None:
        try:
            from apps.api.services.embeddings import embedding_input_limit

            target_chars = int(embedding_input_limit(margin=0.05)["max_input_chars"])
        except Exception:  # noqa: BLE001
            target_chars = 900
    # Reserve room for contextual header in embed input
    body_budget = max(400, int(target_chars) - 200)

    doc_title = document_title_from_name(document_name)
    blocks = _iter_structured_blocks(text)
    has_structure = any(bool(p) for p, _, _ in blocks)

    pieces: list[dict[str, Any]] = []
    if not blocks:
        return pieces

    for path, body, page in blocks:
        if has_structure:
            sec_path = path if path else [doc_title]
        else:
            # Unstructured: top-level = document title (stable cite section)
            sec_path = [doc_title]
        section = section_label(sec_path)

        # Paragraph-aware packing inside the section (same as legacy chunk_text)
        paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        if not paras:
            paras = [body] if body.strip() else []
        buf = ""
        for para in paras:
            if len(buf) + len(para) + 2 <= body_budget:
                buf = f"{buf}\n\n{para}".strip()
            else:
                if buf:
                    pieces.append(
                        _piece(
                            text=buf,
                            section_path=sec_path,
                            section=section,
                            document_title=doc_title,
                            page=page,
                        )
                    )
                if overlap and pieces:
                    tail = pieces[-1]["text"][-overlap:]
                    buf = f"{tail}\n\n{para}".strip()
                    if len(buf) > body_budget:
                        buf = para
                else:
                    buf = para
                # Hard-split oversize paragraphs
                while len(buf) > body_budget:
                    cut = buf[:body_budget]
                    # Prefer sentence boundary
                    sp = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
                    if sp >= body_budget // 2:
                        cut = buf[: sp + 1]
                    pieces.append(
                        _piece(
                            text=cut.strip(),
                            section_path=sec_path,
                            section=section,
                            document_title=doc_title,
                            page=page,
                        )
                    )
                    buf = buf[len(cut) :].strip()
        if buf:
            pieces.append(
                _piece(
                    text=buf,
                    section_path=sec_path,
                    section=section,
                    document_title=doc_title,
                    page=page,
                )
            )
    return pieces


def _piece(
    *,
    text: str,
    section_path: list[str],
    section: str,
    document_title: str,
    page: int | None,
) -> dict[str, Any]:
    body = (text or "").strip()
    return {
        "text": body,
        "page": page,
        "section_path": list(section_path),
        "section": section,
        "index_text": build_index_text(document_title=document_title, section=section, body=body),
        "index_schema": SECTION_CTX_SCHEMA,
    }
