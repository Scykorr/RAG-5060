"""Single source for the live LLM model label (fastagg / capabilities), not stale AppSetting."""

from __future__ import annotations

from typing import Any


def live_llm_model_ref(*, fallback: str | None = None) -> str:
    """Prefer capabilities profile llm_model_ref; else probe; else optional fallback."""
    try:
        from apps.api.services.capabilities.runtime import get_capabilities_snapshot

        snap = get_capabilities_snapshot(refresh_if_stale_sec=60.0)
        pref = ((snap.get("profile") or {}).get("llm_model_ref") or "").strip()
        if pref:
            return pref
        roles = (snap.get("roles") or {}) if isinstance(snap.get("roles"), dict) else {}
        llm = roles.get("llm") or {}
        if isinstance(llm, dict):
            m = (llm.get("model") or llm.get("model_ref") or "").strip()
            if m:
                return m
    except Exception:  # noqa: BLE001
        pass
    try:
        from apps.api.services.capabilities import probe as cap_probe

        st = cap_probe.llm_status()
        m = (st.get("model_ref") or st.get("model") or "").strip()
        if m:
            return m
    except Exception:  # noqa: BLE001
        pass
    return (fallback or "").strip() or "unknown"


def active_model_for_api(db: Any = None, *, ollama_default: str = "qwen3:8b") -> str:
    """
    Label for /system and Model Hub.
    When fastagg/capabilities expose a model — use it.
    AppSetting active_model / qwen3:8b only as Ollama-profile fallback.
    """
    live = live_llm_model_ref(fallback="")
    if live and live != "unknown":
        return live
    if db is not None:
        try:
            from apps.api.models import AppSetting

            row = db.get(AppSetting, "active_model")
            if row and (row.value or "").strip():
                return row.value.strip()
        except Exception:  # noqa: BLE001
            pass
    return ollama_default
