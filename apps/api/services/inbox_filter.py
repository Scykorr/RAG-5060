"""Single inbox path filter for watcher and folder_import."""

from __future__ import annotations

from pathlib import Path

# Directory names that are always scanned as staging (not quarantine).
_STAGING = frozenset({"processed", "failed"})

_TEMP_SUFFIXES = frozenset({".tmp", ".part", ".crdownload", ".download", ".partial"})


def is_inbox_noise_name(name: str) -> bool:
    """True for quarantine/hidden/temp basenames (``, `_hold_*`, `~$…`)."""
    n = name or ""
    if not n:
        return True
    if n.startswith("_") or n.startswith("."):
        return True
    if n.startswith("~$"):
        return True
    low = n.lower()
    if any(low.endswith(suf) for suf in _TEMP_SUFFIXES):
        return True
    return False


def inbox_path_allowed(path: Path, *, root: Path | None = None) -> bool:
    """Allow import only if no path part (except staging roots) is noise.

    Already-indexed docs from former quarantine paths are not deleted by this filter.
    """
    try:
        p = path if isinstance(path, Path) else Path(path)
    except Exception:  # noqa: BLE001
        return False
    if not p.is_file():
        return False
    if is_inbox_noise_name(p.name):
        return False
    parts = list(p.parts)
    if root is not None:
        try:
            parts = list(p.resolve().relative_to(Path(root).resolve()).parts)
        except Exception:  # noqa: BLE001
            parts = list(p.parts)
    for i, part in enumerate(parts[:-1]):  # directories only
        if part in _STAGING and i == 0:
            continue
        if is_inbox_noise_name(part):
            return False
    return True
