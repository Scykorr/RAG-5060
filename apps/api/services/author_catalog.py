"""Load author aliases from configs/author_aliases.json (no hardcoded corpus dicts in callers)."""

from __future__ import annotations

import json
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()
_CACHE: dict[str, Any] | None = None


def _candidates() -> list[Path]:
    here = Path(__file__).resolve()
    roots = [
        here.parents[3],  # repo root when .../apps/api/services/
        here.parents[2],
        Path.cwd(),
        Path("/app"),
    ]
    out: list[Path] = []
    for r in roots:
        out.append(r / "configs" / "author_aliases.json")
        out.append(r / "app" / "configs" / "author_aliases.json")
    return out


def load_author_catalog(*, force: bool = False) -> dict[str, Any]:
    global _CACHE
    with _LOCK:
        if _CACHE is not None and not force:
            return _CACHE
        data: dict[str, Any] = {
            "aliases_ru_to_key": {},
            "filename_tokens": {},
            "display_ru": {},
            "latin_normalize": {},
        }
        for path in _candidates():
            if not path.is_file():
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data.update({k: raw.get(k, data.get(k)) for k in data})
                    data["source_path"] = str(path)
                    break
            except Exception:  # noqa: BLE001
                continue
        _CACHE = data
        return data


def author_aliases() -> dict[str, str]:
    cat = load_author_catalog()
    raw = cat.get("aliases_ru_to_key") or {}
    return {str(k).lower(): str(v) for k, v in raw.items()}


def author_filename_token_map() -> dict[str, tuple[str, ...]]:
    cat = load_author_catalog()
    raw = cat.get("filename_tokens") or {}
    out: dict[str, tuple[str, ...]] = {}
    for k, v in raw.items():
        if isinstance(v, (list, tuple)):
            out[str(k)] = tuple(str(x) for x in v)
    return out


def author_display_ru() -> dict[str, str]:
    cat = load_author_catalog()
    raw = cat.get("display_ru") or {}
    return {str(k).lower(): str(v) for k, v in raw.items()}


def latin_normalize_map() -> dict[str, str]:
    cat = load_author_catalog()
    raw = cat.get("latin_normalize") or {}
    return {str(k).lower(): str(v).lower() for k, v in raw.items()}


@lru_cache(maxsize=1)
def text_banner_aliases() -> dict[str, str]:
    """Short RU stems for «Автор:» banner matching (subset of aliases)."""
    aliases = author_aliases()
    # Prefer nominative-ish short keys (no trailing case endings longer than stem).
    preferred = (
        "пушкин",
        "чехов",
        "толстой",
        "достоевский",
        "гоголь",
        "лермонтов",
        "тургенев",
        "некрасов",
    )
    out: dict[str, str] = {}
    for k in preferred:
        if k in aliases:
            out[k] = aliases[k]
    # Also include any alias that equals canonical lower latin key stem length <= 12
    for ru, key in aliases.items():
        if ru not in out and len(ru) <= 12:
            out.setdefault(ru, key)
    return out
