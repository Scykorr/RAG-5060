"""Robust LLM-judge JSON extraction (code models often wrap/fence/think)."""

from __future__ import annotations

import json
import re
from typing import Any


_LABELS = {"correct", "partial", "incorrect"}


def strip_think(text: str) -> str:
    t = text or ""
    t = re.sub(r"<think>[\s\S]*?</think>", "", t, flags=re.I)
    t = re.sub(r"(?is)^.*?</think>\s*", "", t)
    return t.strip()


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Parse judge payload from messy model output."""

    t = strip_think(text)
    if not t:
        return None
    # Fenced ```json ... ```
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", t, flags=re.I)
    if fence:
        t = fence.group(1).strip()
    # First {...} block
    m = re.search(r"\{[\s\S]*\}", t)
    if m:
        blob = m.group(0)
        # Soft fixes: trailing commas, single quotes
        soft = re.sub(r",\s*}", "}", blob)
        soft = re.sub(r",\s*]", "]", soft)
        for candidate in (blob, soft, soft.replace("'", '"')):
            try:
                obj = json.loads(candidate)
                if isinstance(obj, dict):
                    return obj
            except Exception:  # noqa: BLE001
                continue
    # label=correct style fallback (no braces)
    lm = re.search(r"label[\"'\s:=]+(correct|partial|incorrect)", t, flags=re.I)
    if lm:
        return {"label": lm.group(1).lower(), "supported": True, "reason": "regex_fallback"}
    return None


def normalize_judge_obj(obj: dict[str, Any]) -> dict[str, Any]:
    label = str(obj.get("label") or "incorrect").lower().strip()
    if label not in _LABELS:
        # score as string "1" / "0.5"
        sc = obj.get("score")
        try:
            sf = float(sc)
            if sf >= 0.9:
                label = "correct"
            elif sf >= 0.4:
                label = "partial"
            else:
                label = "incorrect"
        except Exception:  # noqa: BLE001
            label = "incorrect"
    score = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}[label]
    supported = obj.get("supported")
    if isinstance(supported, str):
        supported = supported.strip().lower() in {"1", "true", "yes", "да"}
    return {
        "label": label,
        "score": score,
        "supported": bool(supported) if supported is not None else True,
        "reason": str(obj.get("reason") or "")[:240],
    }
