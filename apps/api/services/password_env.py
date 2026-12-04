"""Best-effort sync of ADMIN_PASSWORD into host-visible env files (upgrade smoke)."""

from __future__ import annotations

import re
from pathlib import Path


def _rewrite_admin_password(path: Path, new_password: str) -> bool:
    if not path.is_file():
        return False
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        return False
    if re.search(r"(?m)^ADMIN_PASSWORD=", text):
        text2 = re.sub(r"(?m)^ADMIN_PASSWORD=.*$", f"ADMIN_PASSWORD={new_password}", text, count=1)
    else:
        text2 = text.rstrip() + f"\nADMIN_PASSWORD={new_password}\n"
    if text2 == text:
        return False
    try:
        path.write_text(text2, encoding="utf-8")
        return True
    except Exception:  # noqa: BLE001
        return False


def sync_admin_password_env(new_password: str) -> dict[str, bool]:
    """Update mounted host env files when writable from the container."""
    from apps.api.services.storage import data_root

    root = data_root()
    # Typical mounts: /var/lib/rag -> install data; host config may be sibling.
    candidates = [
        root / "config" / "rag.env",
        root.parent / "config" / "rag.env",
        Path("/host-config/rag.env"),
        Path("/config/rag.env"),
        root / ".env",
        Path("/app/.env"),
    ]
    # Also try settings-derived paths
    try:
        from apps.api.settings import get_settings

        hint = (get_settings().import_inbox_host_hint or "").strip()
        # unused — keep for future host-control bridge
        _ = hint
    except Exception:  # noqa: BLE001
        pass
    out: dict[str, bool] = {}
    for p in candidates:
        try:
            out[str(p)] = _rewrite_admin_password(p, new_password)
        except Exception:  # noqa: BLE001
            out[str(p)] = False
    return out
