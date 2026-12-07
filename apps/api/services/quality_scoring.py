"""Local quality metrics — retrieval + answer-level (RU) + optional LLM judge."""

from __future__ import annotations

import json
import re
from typing import Any


def norm_ru(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"'“”]", "", s)
    s = re.sub(r"[^\wа-яa-z0-9\s\-]", " ", s, flags=re.UNICODE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def tokens_ru(s: str) -> list[str]:
    return [t for t in norm_ru(s).split() if len(t) >= 2]


def _stem_ru(s: str) -> str:
    s = norm_ru(s)
    for suf in (
        "ого",
        "ему",
        "ами",
        "ями",
        "ах",
        "ях",
        "ов",
        "ев",
        "ей",
        "ом",
        "ем",
        "ую",
        "ая",
        "ое",
        "ые",
        "ие",
        "у",
        "а",
        "я",
        "и",
        "ы",
        "е",
    ):
        if len(s) > len(suf) + 3 and s.endswith(suf):
            return s[: -len(suf)]
    return s


def gold_texts(golds: list[Any]) -> list[str]:
    out: list[str] = []
    for g in golds or []:
        if isinstance(g, dict):
            t = str(g.get("text") or g.get("answer") or "").strip()
        else:
            t = str(g or "").strip()
        if t:
            out.append(t)
    return out


def gold_chunk_ids(golds: list[Any]) -> list[str]:
    out: list[str] = []
    for g in golds or []:
        if isinstance(g, dict):
            cid = g.get("chunk_id") or g.get("gold_chunk_id")
            if cid:
                out.append(str(cid))
            for x in g.get("chunk_ids") or g.get("gold_chunk_ids") or []:
                if x:
                    out.append(str(x))
    # dedupe keep order
    seen: set[str] = set()
    uniq: list[str] = []
    for x in out:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def gold_document_ids(golds: list[Any], fallback: str | None = None) -> list[str]:
    out: list[str] = []
    for g in golds or []:
        if isinstance(g, dict):
            did = g.get("document_id") or g.get("gold_document_id")
            if did:
                out.append(str(did))
    if not out and fallback:
        out.append(str(fallback))
    seen: set[str] = set()
    uniq: list[str] = []
    for x in out:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def contain_hit(answer: str, golds: list[Any]) -> bool:
    """Legacy substring/token overlap (kept for compatibility)."""
    a = norm_ru(answer)
    if not a:
        return False
    as_ = _stem_ru(a)
    for g in gold_texts(golds):
        ng = norm_ru(g)
        if not ng:
            continue
        if ng in a or a in ng:
            return True
        gs = _stem_ru(ng)
        if gs and (gs == as_ or gs in a or as_ in ng):
            return True
        gt = set(ng.split())
        at = set(a.split())
        if gt and len(gt & at) / len(gt) >= 0.8:
            return True
    return False


def token_f1(answer: str, golds: list[Any]) -> float:
    """Best token-F1 of answer vs any gold text (RU-normalized)."""
    pred = tokens_ru(answer)
    if not pred:
        return 0.0
    best = 0.0
    for g in gold_texts(golds):
        gold = tokens_ru(g)
        if not gold:
            continue
        inter = len(set(pred) & set(gold))
        if inter <= 0:
            continue
        prec = inter / len(set(pred))
        rec = inter / len(set(gold))
        if prec + rec <= 0:
            continue
        f1 = 2 * prec * rec / (prec + rec)
        if f1 > best:
            best = f1
    return float(best)


def is_honest_refusal(answer: str) -> bool:
    low = (answer or "").lower()
    return any(
        x in low
        for x in (
            "не найдено в документах",
            "недостаточно данных",
            "не найдено",
            "not found",
        )
    )


def is_formulation_failure(answer: str) -> bool:
    return "не удалось сформулировать" in (answer or "").lower()


def retrieval_metrics(
    *,
    retrieved_chunk_ids: list[str],
    retrieved_doc_ids: list[str],
    gold_cids: list[str],
    gold_dids: list[str],
    k_list: tuple[int, ...] = (5, 10),
) -> dict[str, float]:
    out: dict[str, float] = {}
    for k in k_list:
        top_c = retrieved_chunk_ids[:k]
        top_d = retrieved_doc_ids[:k]
        hit = 0.0
        if gold_cids:
            hit = 1.0 if any(c in top_c for c in gold_cids) else 0.0
        elif gold_dids:
            hit = 1.0 if any(d in top_d for d in gold_dids) else 0.0
        out[f"hit@{k}"] = hit
        if gold_cids:
            found = sum(1 for c in gold_cids if c in top_c)
            out[f"recall@{k}"] = found / max(1, len(gold_cids))
        else:
            out[f"recall@{k}"] = hit
        out[f"doc_hit@{k}"] = 1.0 if (gold_dids and any(d in top_d for d in gold_dids)) else (
            1.0 if (not gold_dids and hit) else 0.0
        )
    return out


def embedding_cosine(a: str, b: str) -> float | None:
    """Cosine via fastagg embedding role; None if unavailable."""
    a = (a or "").strip()
    b = (b or "").strip()
    if not a or not b:
        return None
    try:
        from apps.api.services import embeddings as emb_svc

        out = emb_svc.embed_texts([a[:1500], b[:1500]])
        if not isinstance(out, dict) or not out.get("ok"):
            return None
        vecs = out.get("vectors") or []
        if len(vecs) < 2 or not vecs[0] or not vecs[1]:
            return None
        va, vb = list(vecs[0]), list(vecs[1])
        if len(va) != len(vb):
            return None
        dot = sum(x * y for x, y in zip(va, vb))
        na = sum(x * x for x in va) ** 0.5
        nb = sum(y * y for y in vb) ** 0.5
        if na <= 1e-9 or nb <= 1e-9:
            return None
        return float(dot / (na * nb))
    except Exception:  # noqa: BLE001
        return None


def llm_judge(
    *,
    question: str,
    answer: str,
    golds: list[Any],
    sources: list[str] | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """
    Returns {label, score, raw, supported, judge_status, judge_reason}.
    judge_status: ok | fallback | error
    """
    from apps.api.services.judge_parse import extract_json_object, normalize_judge_obj

    if is_honest_refusal(answer):
        return {
            "label": "honest_refusal",
            "score": None,
            "raw": "",
            "supported": True,
            "judge_status": "ok",
            "judge_reason": None,
        }
    gold_blob = "\n".join(f"- {t}" for t in gold_texts(golds)[:3])
    src_blob = "\n".join((sources or [])[:4])[:2500]
    base_prompt = (
        "Ты локальный судья качества RAG. Оцени ответ модели по шкале:\n"
        "correct=1.0 (смысл совпадает с эталоном и опирается на источники),\n"
        "partial=0.5 (частично верно), incorrect=0.0 (неверно или выдумка).\n"
        "Верни ТОЛЬКО один JSON-объект без markdown и без рассуждений:\n"
        '{"label":"correct|partial|incorrect","supported":true|false,"reason":"кратко"}.\n\n'
        f"Вопрос: {question}\n"
        f"Эталон:\n{gold_blob}\n"
        f"Ответ модели:\n{(answer or '')[:1200]}\n"
        f"Фрагменты:\n{src_blob}"
    )
    strict_prompt = (
        base_prompt
        + "\n\nПОВТОР: выведи только JSON одной строкой. Пример: "
        '{"label":"partial","supported":true,"reason":"неполное совпадение"}.'
    )
    try:
        from apps.api.services.llm_adapter import generate_rag

        last_raw = ""
        for attempt, prompt in enumerate((base_prompt, strict_prompt)):
            raw = generate_rag(question=prompt, numbered_sources=[], model=model, think=False)
            text = (raw.get("text") or "") if isinstance(raw, dict) else str(raw or "")
            last_raw = text
            obj = extract_json_object(text)
            if obj:
                norm = normalize_judge_obj(obj)
                return {
                    **norm,
                    "raw": text[:600],
                    "judge_status": "ok",
                    "judge_reason": None,
                    "attempts": attempt + 1,
                }
        return {
            "label": "error",
            "score": 0.0,
            "raw": last_raw[:600],
            "supported": False,
            "judge_status": "fallback",
            "judge_reason": "unparseable_json",
            "attempts": 2,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "label": "error",
            "score": 0.0,
            "raw": str(exc)[:200],
            "supported": False,
            "judge_status": "fallback",
            "judge_reason": type(exc).__name__,
        }


def score_item(
    *,
    question: str,
    answer: str,
    golds: list[Any],
    retrieved_chunk_ids: list[str],
    retrieved_doc_ids: list[str],
    gold_document_id: str | None = None,
    sources: list[str] | None = None,
    expect_refusal: bool = False,
    use_embeddings: bool = True,
    use_llm_judge: bool = True,
    model: str | None = None,
) -> dict[str, Any]:
    """Full per-item score breakdown."""
    g_cids = gold_chunk_ids(golds)
    g_dids = gold_document_ids(golds, fallback=gold_document_id)
    ret = retrieval_metrics(
        retrieved_chunk_ids=retrieved_chunk_ids,
        retrieved_doc_ids=retrieved_doc_ids,
        gold_cids=g_cids,
        gold_dids=g_dids,
    )
    f1 = token_f1(answer, golds)
    emb = embedding_cosine(answer, " ".join(gold_texts(golds)[:2])) if use_embeddings else None
    legacy = contain_hit(answer, golds)
    judge: dict[str, Any] = {"label": "skipped", "score": None}
    if use_llm_judge:
        judge = llm_judge(question=question, answer=answer, golds=golds, sources=sources, model=model)

    def _blend() -> float:
        parts = [f1]
        if emb is not None:
            parts.append(max(0.0, float(emb)))
        parts.append(float(ret.get("hit@5") or 0.0))
        # Legacy contain soft-boosts paraphrases of the gold span
        if legacy:
            parts.append(1.0)
        return sum(parts) / max(1, len(parts))

    judge_status = str(judge.get("judge_status") or "ok")
    # Primary quality_score: prefer LLM judge; on judge error fall back to F1/emb/retrieval.
    if expect_refusal:
        primary = 1.0 if is_honest_refusal(answer) else 0.0
        judge_score = primary
        judge_status = "ok"
    elif is_formulation_failure(answer):
        primary = 0.0
        judge_score = 0.0
        judge_status = "ok"
    elif judge.get("label") == "honest_refusal":
        # Refusal when gold exists → wrong
        primary = 0.0 if gold_texts(golds) else 1.0
        judge_score = primary
        judge_status = "ok"
    elif judge.get("label") in {"correct", "partial", "incorrect"} and isinstance(
        judge.get("score"), (int, float)
    ) and judge_status == "ok":
        primary = float(judge["score"])
        judge_score = primary
    else:
        primary = _blend()
        judge_score = None
        if judge_status != "fallback":
            judge_status = "fallback"
            judge["judge_status"] = "fallback"
            judge["judge_reason"] = judge.get("judge_reason") or "judge_unavailable"

    return {
        "quality_score": primary,
        "token_f1": f1,
        "embedding_cosine": emb,
        "legacy_contain_hit": legacy,
        "retrieval": ret,
        "judge": judge,
        "judge_score": judge_score,
        "judge_status": judge_status,
        "judge_reason": judge.get("judge_reason"),
        "gold_chunk_ids": g_cids,
        "gold_document_ids": g_dids,
    }


def level_from_score(score: float) -> str:
    if score >= 0.90:
        return "strong"
    if score >= 0.75:
        return "good"
    if score >= 0.55:
        return "ok"
    return "low"


def aggregate_run(results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        return {"quality_score": 0.0, "hits": 0, "total": 0, "components": {}}
    n = len(results)
    qs = [float(r.get("quality_score") or 0.0) for r in results]
    f1s = [float(r.get("token_f1") or 0.0) for r in results]
    embs = [float(r["embedding_cosine"]) for r in results if r.get("embedding_cosine") is not None]
    hit5 = [float((r.get("retrieval") or {}).get("hit@5") or 0.0) for r in results]
    hit10 = [float((r.get("retrieval") or {}).get("hit@10") or 0.0) for r in results]
    doc5 = [float((r.get("retrieval") or {}).get("doc_hit@5") or 0.0) for r in results]
    judge_ok = sum(1 for r in results if (r.get("judge") or {}).get("label") == "correct")
    judge_part = sum(1 for r in results if (r.get("judge") or {}).get("label") == "partial")
    return {
        "quality_score": sum(qs) / n,
        "hits": sum(1 for x in qs if x >= 0.5),
        "total": n,
        "components": {
            "mean_token_f1": sum(f1s) / n,
            "mean_embedding_cosine": (sum(embs) / len(embs)) if embs else None,
            "mean_hit@5": sum(hit5) / n,
            "mean_hit@10": sum(hit10) / n,
            "mean_doc_hit@5": sum(doc5) / n,
            "judge_correct": judge_ok,
            "judge_partial": judge_part,
            "judge_agreement_proxy": (judge_ok + 0.5 * judge_part) / n,
        },
    }
