"""Ingest-time text normalizer: markup junk + pre-reform orthography (L1b Step 2)."""

from __future__ import annotations

import re
from typing import Any

from apps.api.services.graph_text_clean import normalize_homoglyphs

NORMALIZER_VERSION = "text-norm-v1"

# MediaWiki / Wikisource debris
_MARKUP_RES = [
    re.compile(r"__NOEDITSECTION__", re.I),
    re.compile(r"__NOTOC__", re.I),
    re.compile(r"__TOC__", re.I),
    re.compile(r"\{\{[^}]{0,200}\}\}"),  # simple templates
    re.compile(r"\[\[(?:File|Файл|Category|Категория):[^\]]*\]\]", re.I),
    re.compile(r"</?pages?[^>]*>", re.I),
    re.compile(r"\{\|[\s\S]{0,500}?\|\}"),  # wikitable stubs
]

# Pre-reform Cyrillic → modern (single-char map; digraphs handled separately)
_PRE_REFORM = str.maketrans(
    {
        "ѣ": "е",
        "Ѣ": "Е",
        "і": "и",
        "І": "И",
        "ѳ": "ф",
        "Ѳ": "Ф",
        "ѵ": "и",
        "Ѵ": "И",
        "ѡ": "о",
        "Ѡ": "О",
        "ѧ": "я",
        "Ѧ": "Я",
        "ѫ": "у",
        "Ѫ": "У",
    }
)
_PRE_REFORM_DIGRAPHS = (
    ("ѯ", "кс"),
    ("Ѯ", "Кс"),
    ("ѱ", "пс"),
    ("Ѱ", "Пс"),
)
# Trailing hard sign after consonants at word end (simplified)
_HARD_SIGN_END = re.compile(r"([бвгджзклмнпрстфхцчшщБВГДЖЗКЛМНПРСТФХЦЧШЩ])ъ(?=\s|[.,;:!?\"»)]|$)")


def strip_markup(text: str) -> tuple[str, int]:
    hits = 0
    out = text
    for rx in _MARKUP_RES:
        out, n = rx.subn(" ", out)
        hits += n
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip(), hits


def normalize_pre_reform(text: str) -> tuple[str, int]:
    hits = 0
    for ch in ("ѣ", "Ѣ", "і", "І", "ѳ", "Ѳ", "ѵ", "Ѵ"):
        hits += text.count(ch)
    out = text.translate(_PRE_REFORM)
    for old, new in _PRE_REFORM_DIGRAPHS:
        n = out.count(old)
        if n:
            hits += n
            out = out.replace(old, new)
    out, n = _HARD_SIGN_END.subn(r"\1", out)
    hits += n
    return out, hits


def normalize_document_text(text: str) -> tuple[str, dict[str, Any]]:
    """Return cleaned text + quality/provenance metrics."""

    original_len = len(text or "")
    cleaned = text or ""
    markup_hits = 0
    prereform_hits = 0
    homo_fixes = 0

    cleaned, markup_hits = strip_markup(cleaned)
    cleaned, prereform_hits = normalize_pre_reform(cleaned)
    cleaned, fixes = normalize_homoglyphs(cleaned)
    homo_fixes = len(fixes)

    # Truncation / fragment heuristic
    ends_abrupt = bool(cleaned) and cleaned[-1] not in ".!?…»\"'" and len(cleaned) > 80
    quality = 1.0
    if original_len > 0:
        quality -= min(0.25, markup_hits / max(10, original_len / 200))
        quality -= min(0.2, prereform_hits / max(20, original_len / 100))
    if ends_abrupt:
        quality -= 0.05
    if original_len < 50:
        quality -= 0.3
    quality = max(0.0, round(quality, 3))

    meta = {
        "normalizer_version": NORMALIZER_VERSION,
        "original_chars": original_len,
        "cleaned_chars": len(cleaned),
        "markup_hits": markup_hits,
        "prereform_hits": prereform_hits,
        "homoglyph_fixes": homo_fixes,
        "ends_abrupt": ends_abrupt,
        "text_quality": quality,
    }
    return cleaned, meta
