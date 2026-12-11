"""Robust LLM-judge JSON extraction (code models often wrap/fence/think)."""

from __future__ import annotations

import json
import re
from typing import Any


_LABELS = {"correct", "partial", "incorrect"}
_VERDICT_ALIASES = {
    "correct": "correct",
    "верно": "correct",
    "верный": "correct",
    "partial": "partial",
    "частично": "partial",
    "частичный": "partial",
    "incorrect": "incorrect",
    "неверно": "incorrect",
    "неверный": "incorrect",
    "wrong": "incorrect",
}


def strip_think(text: str) -> str:
    t = text or ""
    t = re.sub(r"<think>[\s\S]*?</think>", "", t, flags=re.I)
    # Unclosed think: drop from <think> to end or until first {
    t = re.sub(r"(?is)<think>.*?(?=\{|$)", "", t)
    t = re.sub(r"(?is)^.*?</think>\s*", "", t)
    return t.strip()


def _first_balanced_object(text: str) -> str | None:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Parse judge payload from messy model output."""

    t = strip_think(text)
    if not t:
        return None
    # Fenced ```json ... ```
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", t, flags=re.I)
    if fence:
        t = fence.group(1).strip()
    blob = _first_balanced_object(t)
    if blob:
        soft = re.sub(r",\s*}", "}", blob)
        soft = re.sub(r",\s*]", "]", soft)
        for candidate in (blob, soft, soft.replace("'", '"')):
            try:
                obj = json.loads(candidate)
                if isinstance(obj, dict):
                    return obj
            except Exception:  # noqa: BLE001
                continue
    # label=correct / verdict=partial style
    lm = re.search(
        r"(?:label|verdict)[\"'\s:=]+(correct|partial|incorrect|верно|частично|неверно)",
        t,
        flags=re.I,
    )
    if lm:
        raw = lm.group(1).lower()
        return {
            "label": _VERDICT_ALIASES.get(raw, raw),
            "supported": True,
            "reason": "regex_fallback",
        }
    return None


def validate_judge_schema(obj: dict[str, Any] | None) -> dict[str, Any] | None:
    """Accept only correct|partial|incorrect (label or verdict). None if invalid."""
    if not isinstance(obj, dict):
        return None
    raw = obj.get("label")
    if raw is None:
        raw = obj.get("verdict")
    if raw is None and obj.get("score") is not None:
        return obj  # normalize_judge_obj maps score → label
    if raw is None:
        return None
    key = str(raw).lower().strip()
    mapped = _VERDICT_ALIASES.get(key)
    if mapped is None and key not in _LABELS:
        # score-only objects still ok
        if obj.get("score") is not None:
            return obj
        return None
    out = dict(obj)
    out["label"] = mapped or key
    return out


def normalize_judge_obj(obj: dict[str, Any]) -> dict[str, Any]:
    raw_label = obj.get("label")
    if raw_label is None:
        raw_label = obj.get("verdict")
    label = str(raw_label or "incorrect").lower().strip()
    label = _VERDICT_ALIASES.get(label, label)
    if label not in _LABELS:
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
    missing = obj.get("missing")
    if missing is not None and not isinstance(missing, list):
        missing = [str(missing)]
    return {
        "label": label,
        "score": score,
        "supported": bool(supported) if supported is not None else True,
        "reason": str(obj.get("reason") or "")[:240],
        "missing": [str(x) for x in (missing or [])][:12],
    }


def cap_label(label: str, ceiling: str | None) -> str:
    """Lower label to ceiling when prechecks forbid a higher grade."""
    order = {"incorrect": 0, "partial": 1, "correct": 2}
    lab = label if label in order else "incorrect"
    if not ceiling or ceiling not in order:
        return lab
    if order[lab] > order[ceiling]:
        return ceiling
    return lab
