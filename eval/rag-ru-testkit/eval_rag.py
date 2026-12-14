# -*- coding: utf-8 -*-
"""
eval_rag.py — стендовая оценка RAG-5060 по qa.jsonl (stdlib).

Адаптировано под test2 :28082:
  POST /api/auth/login (cookie) → POST /api/chat {question, history:[]} без session_id
  (новая сессия на каждый вопрос). Граф: AppSetting graph_assist_enabled через docker/psql.

Оригинальный SHA256 из SHA256SUMS.txt сохранён в ORIGINAL_EVAL_RAG_SHA256.txt рядом.
"""
from __future__ import annotations

import argparse
import csv
import http.cookiejar
import json
import os
import re
import statistics
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_QA = HERE / "qa.jsonl"
FASTAGG_HEALTH = "http://127.0.0.1:11435/api/health"
PG_CONTAINER = os.environ.get("RAG_TEST2_PG", "rag5060test2-postgres-1")

# Отказ = явный отказ корпуса. НЕ включать «не удалось сформулировать; фрагмент источника».
REFUSAL_RE = re.compile(
    r"(нет ответа|в документах нет|в документах не|в предоставленных документах нет|"
    r"в найденных (документах|фрагментах)[^.]{0,60}(нет|не содержит|не наш|недостаточно)|"
    r"не найден[оа]? в (документах|загруженных|индексе)|не найдено в документах|"
    r"недостаточно данных в найденных фрагментах|недостаточно (данных|информации)|"
    r"нет информации|нет данных|не содержится|"
    r"не могу (ответить|найти)|невозможно (ответить|определить)|отсутству|"
    r"в загруженных документах .+ нет|подходящих названий в индексе тоже не нашлось)",
    re.I,
)

ORIGINAL_SHA = "см. SHA256SUMS.txt → eval_rag.py"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn" or c == "\u0306")
    s = unicodedata.normalize("NFC", s).lower().replace("ё", "е")
    s = re.sub(r"[^\w\s$%.,]", " ", s)
    s = re.sub(r"(?<=\d)[ \u00a0](?=\d{3}\b)", "", s)
    s = re.sub(r"[.,](?!\d)", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s: str):
    return norm(s).split()


def stem(t: str) -> str:
    return t[:5]


def token_f1(pred: str, ref: str) -> float:
    p, r = tokens(pred), tokens(ref)
    if not p or not r:
        return 0.0
    common = sum((Counter(p) & Counter(r)).values())
    if common == 0:
        return 0.0
    pr, rc = common / len(p), common / len(r)
    return 2 * pr * rc / (pr + rc)


def stem_recall(pred: str, ref: str) -> float:
    ps = set(stem(t) for t in tokens(pred))
    rs = [stem(t) for t in tokens(ref) if len(t) > 2 or t.isdigit()]
    return sum(1 for t in rs if t in ps) / len(rs) if rs else 0.0


def is_refusal(ans: str) -> bool:
    a = ans or ""
    # honest_extractive excerpt is NOT a refusal
    if "не удалось сформулировать" in a.lower() and "фрагмент источника" in a.lower():
        return False
    return bool(REFUSAL_RE.search(a))


def reference_text(q: dict) -> str:
    """Gold answer text — supports testkit ``reference_answer`` and pack ``expected_answer``."""

    return (q.get("reference_answer") or q.get("expected_answer") or "") if q else ""


def gold_source_files(q: dict) -> list[str]:
    """Gold doc list — supports ``source_files`` / ``source_file`` / ``gold_docs``."""

    files = q.get("source_files") or ([] if not q.get("source_file") else [q["source_file"]])
    if not files:
        files = list(q.get("gold_docs") or [])
    return [f for f in files if f]


def answer_ok(q: dict, ans: str) -> bool:
    if q["type"] in ("unanswerable", "parametric_trap"):
        return is_refusal(ans)
    na = norm(ans)
    al = [norm(a) for a in (q.get("answer_aliases") or []) if a]
    if al:
        hits = [a for a in al if a in na or (len(a) > 5 and stem_recall(ans, a) >= 0.99)]
        if q["type"] == "overview":
            return len(hits) / len(al) >= 0.6
        return len(hits) >= 1
    return stem_recall(ans, reference_text(q)) >= 0.5


def _name_blob(name: str) -> list[str]:
    stem_name = norm(os.path.splitext(name)[0])
    short = norm(stem_name.split("__", 1)[-1])
    return [stem_name, short]


def norm_doc_key(name: str) -> str:
    """Comparable doc key for filenames and UI citation labels.

    Handles ``normative_Title.md`` vs UI ``normative Title — normative`` by
    dropping extension, unifying ``_``/spaces, and stripping a trailing tag that
    repeats the leading corpus token.
    """

    raw = (name or "").replace("\\", "/").split("/")[-1]
    stem = os.path.splitext(raw)[0].replace("_", " ").strip()
    # Strip trailing " — <tag>" when <tag> equals the leading token (UI cite label).
    m = re.match(
        r"^(?P<head>\S+)\s+(?P<body>.+?)\s*[—\-]\s*(?P<tag>\S+)\s*$",
        stem,
    )
    if m and m.group("head").casefold().replace("ё", "е") == m.group("tag").casefold().replace(
        "ё", "е"
    ):
        stem = f"{m.group('head')} {m.group('body')}".strip()
    return norm(stem)


def doc_name_keys(name: str) -> list[str]:
    """Keys for substring match: full key and key without leading corpus token."""

    key = norm_doc_key(name)
    if not key:
        return []
    out = [key]
    toks = key.split()
    if toks and toks[0] in {"normative", "classic", "wildlife", "testkit"} and len(toks) > 1:
        out.append(" ".join(toks[1:]))
    # legacy underscore-aware blob keys (still useful for plain filenames)
    for k in _name_blob(name):
        if k and k not in out:
            out.append(k)
    return out


def doc_names_match(gold_name: str, observed: str) -> bool:
    obs = norm_doc_key(observed)
    if not obs:
        return False
    for k in doc_name_keys(gold_name):
        if k and (k in obs or obs in k):
            return True
    return False


def retrieved_docs(retrieved) -> list[str]:
    out = []
    for r in retrieved or []:
        if isinstance(r, dict):
            out.append(r.get("document") or r.get("filename") or r.get("name") or "")
        else:
            out.append(str(r))
    return out


def source_hit_at5(q: dict, retrieved) -> dict:
    docs = retrieved_docs(retrieved)[:5]
    files = gold_source_files(q)
    hits = []
    for f in files:
        hits.append(any(doc_names_match(f, d) for d in docs))
    return {
        "files": files,
        "any": int(any(hits)) if hits else "",
        "all": int(all(hits)) if hits else "",
        "hits": hits,
    }


def citation_hit(q: dict, citations) -> int | str:
    files = gold_source_files(q)
    if not files:
        return ""
    observed: list[str] = []
    for c in citations or []:
        if isinstance(c, dict):
            observed.append(str(c.get("document") or ""))
            observed.append(str(c.get("section") or ""))
            observed.append(str(c.get("label") or ""))
        else:
            observed.append(str(c))
    observed = [o for o in observed if o and o != "None"]
    return int(any(any(doc_names_match(f, o) for o in observed) for f in files))


def slim_retrieved(retrieved) -> list[dict]:
    out = []
    for i, r in enumerate((retrieved or [])[:5], start=1):
        if not isinstance(r, dict):
            out.append({"rank": i, "raw": str(r)[:500]})
            continue
        out.append(
            {
                "rank": r.get("rank") or i,
                "document": r.get("document"),
                "chunk_id": r.get("chunk_id"),
                "section": r.get("section"),
                "text": (r.get("text") or "")[:500],
                "stage": r.get("stage"),
            }
        )
    return out


def _page_str(page) -> str:
    """Normalize citation page for logs/CSV (int or numeric str → digits; else empty)."""
    if page is None or page is False:
        return ""
    if isinstance(page, bool):
        return ""
    if isinstance(page, int):
        return str(page) if page > 0 else ""
    s = str(page).strip()
    if not s or s.lower() in {"none", "null", "nan"}:
        return ""
    digits = "".join(ch for ch in s if ch.isdigit())
    return digits or ""


def slim_citations(citations) -> list[dict]:
    out = []
    for c in citations or []:
        if not isinstance(c, dict):
            out.append({"raw": str(c)[:300]})
            continue
        out.append(
            {
                "document": c.get("document"),
                "version_id": c.get("version_id"),
                "section": c.get("section") or "",
                "section_empty": not bool(c.get("section")),
                "page": _page_str(c.get("page")),
                "quote": (c.get("quote") or "")[:200],
                "quote_verified": c.get("quote_verified"),
                "label_index": c.get("label_index"),
            }
        )
    return out


def set_graph_assist(enabled: bool) -> str:
    val = "1" if enabled else "0"
    sql = (
        f"INSERT INTO app_settings(key,value) VALUES('graph_assist_enabled','{val}') "
        f"ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value;"
    )
    subprocess.check_call(
        ["docker", "exec", PG_CONTAINER, "psql", "-U", "rag", "-d", "rag", "-c", sql],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return val


def get_graph_assist() -> str:
    try:
        return subprocess.check_output(
            [
                "docker",
                "exec",
                PG_CONTAINER,
                "psql",
                "-U",
                "rag",
                "-d",
                "rag",
                "-tAc",
                "SELECT value FROM app_settings WHERE key='graph_assist_enabled';",
            ],
            text=True,
        ).strip()
    except Exception as e:
        return f"error:{e}"


def login(opener, base: str, login_name: str, password: str, timeout: int = 60) -> None:
    data = json.dumps({"login": login_name, "password": password}, ensure_ascii=False).encode()
    req = urllib.request.Request(
        base.rstrip("/") + "/api/auth/login",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(req, timeout=timeout) as r:
        if r.status != 200:
            raise RuntimeError(f"login HTTP {r.status}")


def fastagg_health_ok() -> bool:
    try:
        with urllib.request.urlopen(FASTAGG_HEALTH, timeout=15) as r:
            body = json.loads(r.read().decode("utf-8", "replace"))
        # restart markers if present
        if isinstance(body, dict):
            if body.get("restarting") or body.get("starting"):
                return True  # allow retry
            roles = (body.get("roles") or {}).get("llm") or {}
            st = (roles.get("state") or "").lower()
            if st in {"starting", "restarting", "loading"}:
                return True
            return st in {"available", "ready", "ok", ""} or body.get("ok") is True
        return True
    except Exception:
        return False


def ask_chat(opener, base: str, question: str, timeout: int = 300) -> dict:
    """Sequential chat with 429/503 Retry-After handling. New session: no session_id, history=[]."""
    url = base.rstrip("/") + "/api/chat"
    body = {"question": question, "history": []}
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    retries = 0
    last_status = 0
    t0 = time.time()
    raw_text = ""
    js = None
    error_code = None

    for attempt in range(0, 4):  # initial + up to 3 retries
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with opener.open(req, timeout=timeout) as r:
                raw_text = r.read().decode("utf-8", "replace")
                last_status = r.status
                retry_after = r.headers.get("Retry-After")
        except urllib.error.HTTPError as e:
            raw_text = e.read().decode("utf-8", "replace")
            last_status = e.code
            retry_after = e.headers.get("Retry-After") if e.headers else None
            if last_status == 429 and attempt < 3:
                wait = float(retry_after or "2")
                time.sleep(max(0.5, wait))
                retries += 1
                continue
            if last_status == 503 and retry_after and attempt < 3:
                wait = float(retry_after or "2")
                time.sleep(max(0.5, wait))
                retries += 1
                continue
            if last_status == 503 and not retry_after:
                # one health check; retry only if restarting
                if attempt == 0 and fastagg_health_ok():
                    # only retry if health suggests restart — probe once more after short wait
                    time.sleep(2)
                    if fastagg_health_ok():
                        # if still available, treat as overflow/unavailable — do not blind retry
                        error_code = "context_overflow_or_unavailable"
                        break
                error_code = "unavailable_503"
                break
            error_code = f"http_{last_status}"
            break
        except Exception as e:
            last_status = 0
            raw_text = str(e)
            error_code = type(e).__name__
            break
        else:
            break

    sec = time.time() - t0
    try:
        js = json.loads(raw_text) if raw_text and raw_text[0] in "{[" else None
    except Exception:
        js = None

    answer = ""
    retrieved = []
    citations = []
    generation_path = None
    guard_reason = None
    quality = {}
    if isinstance(js, dict):
        answer = js.get("answer") or ""
        retrieved = js.get("retrieved") or []
        citations = js.get("citations") or []
        quality = js.get("quality") or {}
        generation_path = quality.get("generation_path") or js.get("outcome") or js.get("status")
        guard_reason = quality.get("guard_reason") or quality.get("answer_guard") or quality.get("polish")
        if not generation_path:
            generation_path = "не доступна"
    else:
        answer = raw_text if isinstance(raw_text, str) else ""
        generation_path = "не доступна"

    return {
        "status": last_status,
        "seconds": sec,
        "latency_sec": round(sec, 3),
        "answer": answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False),
        "retrieved": retrieved if isinstance(retrieved, list) else [],
        "citations": citations if isinstance(citations, list) else [],
        "generation_path": generation_path,
        "guard_reason": guard_reason,
        "quality": quality if isinstance(quality, dict) else {},
        "retries": retries,
        "error_code": error_code,
        "raw": js if js is not None else raw_text,
    }


def percentile(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * p
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    if f == c:
        return xs[f]
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def main() -> int:
    ap = argparse.ArgumentParser(description="Стендовая оценка RAG-5060 / qa.jsonl")
    ap.add_argument("--qa", default=str(DEFAULT_QA))
    ap.add_argument("--base-url", default=os.environ.get("RAG_BASE_URL", "http://127.0.0.1:28082"))
    ap.add_argument("--login", default=os.environ.get("RAG_LOGIN", "admin"))
    ap.add_argument("--password", default=os.environ.get("RAG_PASSWORD", "admin"))
    ap.add_argument("--timeout", type=int, default=600, help="HTTP timeout sec (default 600; min recommended 300)")
    ap.add_argument("--only", default="", help="типы через запятую")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--graph", choices=["off", "on", "keep"], default="keep")
    ap.add_argument("--out", default="results")
    ap.add_argument("--restore-graph", default="", help="значение graph_assist_enabled после прогона (0/1)")
    args = ap.parse_args()

    qa_path = Path(args.qa)
    if not qa_path.is_file():
        qa_path = HERE / args.qa
    qa = [json.loads(l) for l in qa_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.only:
        qa = [q for q in qa if q["type"] in args.only.split(",")]
    if args.limit:
        qa = qa[: args.limit]

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(exist_ok=True)

    graph_before = get_graph_assist()
    if args.graph == "off":
        set_graph_assist(False)
    elif args.graph == "on":
        set_graph_assist(True)
    graph_now = get_graph_assist()
    (out_dir / "graph_mode.json").write_text(
        json.dumps({"before": graph_before, "mode": args.graph, "now": graph_now}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    login(opener, args.base_url, args.login, args.password, timeout=min(60, args.timeout))

    rows = []
    raw_jsonl = (out_dir / "raw.jsonl").open("w", encoding="utf-8")
    try:
        for i, q in enumerate(qa, 1):
            res = ask_chat(opener, args.base_url, q["question"], timeout=args.timeout)
            ans = res["answer"] or ""
            retrieved = res["retrieved"]
            citations = res["citations"]
            refused = is_refusal(ans)
            sh = source_hit_at5(q, retrieved)
            ch = citation_hit(q, citations)
            ok = answer_ok(q, ans)
            f1 = (
                round(token_f1(ans, q.get("reference_answer") or ""), 3)
                if q["type"] not in ("unanswerable", "parametric_trap")
                else ""
            )
            row = {
                "id": q["id"],
                "type": q["type"],
                "topic": q.get("topic", ""),
                "status": res["status"],
                "latency_sec": res["latency_sec"],
                "seconds": round(res["seconds"], 2),
                "retries": res["retries"],
                "error_code": res.get("error_code") or "",
                "answer_ok": int(ok),
                "token_f1": f1,
                "source_hit@5_any": sh["any"],
                "source_hit@5_all": sh["all"],
                "citation_hit": ch,
                "refused": int(refused),
                "generation_path": res.get("generation_path"),
                "guard_reason": json.dumps(res.get("guard_reason"), ensure_ascii=False)
                if not isinstance(res.get("guard_reason"), str) and res.get("guard_reason") is not None
                else (res.get("guard_reason") or ""),
                "question": q["question"],
                "reference_answer": q.get("reference_answer") or "",
                "answer": ans.replace("\n", " ")[:2000],
                "graph_mode": args.graph,
            }
            rows.append(row)

            raw_payload = {
                "id": q["id"],
                "question": q["question"],
                "type": q["type"],
                "status": res["status"],
                "latency_sec": res["latency_sec"],
                "retries": res["retries"],
                "error_code": res.get("error_code"),
                "answer": ans,
                "retrieved": slim_retrieved(retrieved),
                "citations": slim_citations(citations),
                "generation_path": res.get("generation_path"),
                "guard_reason": res.get("guard_reason"),
                "quality": res.get("quality"),
                "raw_response": res["raw"],
                "metrics_preview": {
                    "token_f1": f1,
                    "source_hit@5": sh,
                    "citation_hit": ch,
                    "refused": int(refused),
                    "answer_ok": int(ok),
                },
            }
            (raw_dir / f"{q['id']}.json").write_text(
                json.dumps(raw_payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            raw_jsonl.write(json.dumps(raw_payload, ensure_ascii=False) + "\n")
            raw_jsonl.flush()
            print(
                f"[{i}/{len(qa)}] {q['id']} {q['type']:<16} http={res['status']} "
                f"ok={int(ok)} path={res.get('generation_path')} {res['latency_sec']:.1f}s "
                f"retries={res['retries']}",
                flush=True,
            )
    finally:
        raw_jsonl.close()
        if args.restore_graph in {"0", "1"}:
            set_graph_assist(args.restore_graph == "1")
        elif args.graph != "keep" and graph_before in {"0", "1"}:
            set_graph_assist(graph_before == "1")

    if not rows:
        print("no rows", file=sys.stderr)
        return 1

    with (out_dir / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    # alias name from prompt
    with (out_dir / "report.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    def avg(xs):
        xs = [x for x in xs if x != "" and x is not None]
        return round(sum(xs) / len(xs), 3) if xs else None

    lats = [r["latency_sec"] for r in rows if isinstance(r["latency_sec"], (int, float))]
    summary = {
        "questions": len(rows),
        "graph_mode": args.graph,
        "latency": {
            "mean": avg(lats),
            "p50": round(percentile(lats, 0.50), 3) if lats else None,
            "p95": round(percentile(lats, 0.95), 3) if lats else None,
        },
        "by_type": {},
        "overall": {},
    }
    for t in sorted(set(r["type"] for r in rows)):
        rs = [r for r in rows if r["type"] == t]
        d = {"n": len(rs), "mean_latency_sec": avg([r["latency_sec"] for r in rs])}
        if t in ("unanswerable", "parametric_trap"):
            d["refusal_accuracy"] = avg([r["refused"] for r in rs])
            d["hallucination_rate"] = (
                round(1 - d["refusal_accuracy"], 3) if d["refusal_accuracy"] is not None else None
            )
        else:
            d.update(
                answer_ok_rate=avg([r["answer_ok"] for r in rs]),
                mean_token_f1=avg([r["token_f1"] for r in rs if r["token_f1"] != ""]),
                source_hit_at5_any=avg([r["source_hit@5_any"] for r in rs if r["source_hit@5_any"] != ""]),
                source_hit_at5_all=avg([r["source_hit@5_all"] for r in rs if r["source_hit@5_all"] != ""]),
                citation_hit=avg([r["citation_hit"] for r in rs if r["citation_hit"] != ""]),
                false_refusal_rate=avg([r["refused"] for r in rs]),
            )
        # generation_path distribution
        paths = Counter(r.get("generation_path") or "?" for r in rs)
        d["generation_path"] = dict(paths)
        summary["by_type"][t] = d

    ans_rows = [r for r in rows if r["type"] not in ("unanswerable", "parametric_trap")]
    neg_rows = [r for r in rows if r["type"] in ("unanswerable", "parametric_trap")]
    summary["overall"] = {
        "answerable_ok_rate": avg([r["answer_ok"] for r in ans_rows]),
        "mean_token_f1": avg([r["token_f1"] for r in ans_rows if r["token_f1"] != ""]),
        "source_hit_at5_any": avg([r["source_hit@5_any"] for r in ans_rows if r["source_hit@5_any"] != ""]),
        "citation_hit": avg([r["citation_hit"] for r in ans_rows if r["citation_hit"] != ""]),
        "refusal_accuracy_on_negatives": avg([r["refused"] for r in neg_rows]),
        "hallucination_rate_on_negatives": (
            round(1 - avg([r["refused"] for r in neg_rows]), 3) if neg_rows else None
        ),
        "false_refusal_rate_on_answerable": avg([r["refused"] for r in ans_rows]),
        "generation_path": dict(Counter(r.get("generation_path") or "?" for r in rows)),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== ИТОГ ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nФайлы: {out_dir}\\raw\\*.json, raw.jsonl, results.csv, summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
