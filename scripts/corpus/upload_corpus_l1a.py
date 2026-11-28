#!/usr/bin/env python3
"""Upload ru_classic corpus to RAG API in batches (stdlib + cookie jar)."""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def req(opener, base: str, method: str, path: str, data=None, headers=None, timeout=300):
    body = None
    hdrs = {"Accept": "application/json", **(headers or {})}
    if isinstance(data, (bytes, bytearray)):
        body = data
    elif data is not None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
    r = urllib.request.Request(base + path, data=body, method=method, headers=hdrs)
    t0 = time.perf_counter()
    try:
        with opener.open(r, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            dt = time.perf_counter() - t0
            try:
                payload = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                payload = raw
            return resp.status, payload, dt
    except urllib.error.HTTPError as e:
        dt = time.perf_counter() - t0
        raw = e.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            payload = raw
        return e.code, payload, dt


def multipart(filename: str, content: bytes, field: str = "file") -> tuple[bytes, str]:
    boundary = "----L1aBoundary9"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    return head + content + tail, f"multipart/form-data; boundary={boundary}"


def qdrant_stats(opener, base: str) -> dict:
    # via api container is better; here use admin/system if present
    code, payload, _ = req(opener, base, "GET", "/api/admin/system")
    return {"admin_status": code, "admin": payload if isinstance(payload, dict) else None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:28080")
    ap.add_argument("--root", type=Path, default=ROOT / "data" / "corpus" / "ru_classic")
    ap.add_argument("--batch-size", type=int, default=50)
    ap.add_argument("--login", default="admin")
    ap.add_argument("--password", default="admin")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--state", type=Path, default=None, help="idempotency state json")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    state_path = args.state or (args.out / "upload_state.json")
    state = {"uploaded_sha256": []}
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
    done = set(state.get("uploaded_sha256") or [])

    cj = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    code, login, _ = req(opener, args.base, "POST", "/api/auth/login", {"login": args.login, "password": args.password})
    if code != 200:
        raise SystemExit(f"login failed: {code} {login}")

    # Prefer classic_ prefix for retrieval
    req(
        opener,
        args.base,
        "POST",
        "/api/admin/chat-eval-config",
        {"retrieval_filename_prefix": "classic_", "chat_prompt_mode": "extractive"},
    )

    metas = sorted(args.root.rglob("*.meta.json"))
    items = []
    for mp in metas:
        meta = json.loads(mp.read_text(encoding="utf-8"))
        txt = mp.with_name(mp.name.replace(".meta.json", ".txt"))
        if not txt.exists():
            continue
        items.append((meta, txt))

    pending = [(m, t) for m, t in items if m.get("sha256") not in done]
    print(f"total={len(items)} pending={len(pending)} already={len(done)}")

    batches = []
    for i in range(0, len(pending), args.batch_size):
        batches.append(pending[i : i + args.batch_size])

    batch_reports = []
    for bi, batch in enumerate(batches, 1):
        t_batch0 = time.perf_counter()
        uploaded = []
        for meta, txt in batch:
            content = txt.read_bytes()
            fname = meta.get("upload_filename") or f"classic_{txt.stem}.txt"
            body, ctype = multipart(fname, content)
            code, payload, dt = req(
                opener,
                args.base,
                "POST",
                "/api/documents",
                data=body,
                headers={"Content-Type": ctype},
                timeout=600,
            )
            ok = code in (200, 201, 202) and isinstance(payload, dict) and payload.get("status") == "ready"
            uploaded.append(
                {
                    "ok": ok,
                    "status_code": code,
                    "ms": round(dt * 1000, 1),
                    "title": meta.get("title"),
                    "author": meta.get("author"),
                    "sha256": meta.get("sha256"),
                    "filename": fname,
                    "response": payload,
                }
            )
            if ok and meta.get("sha256"):
                done.add(meta["sha256"])
            print(f"  batch{bi} {meta.get('author')}/{meta.get('title')} -> {code} {dt:.2f}s")
        state["uploaded_sha256"] = sorted(done)
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        batch_sec = time.perf_counter() - t_batch0
        report = {
            "batch": bi,
            "size": len(batch),
            "ok_count": sum(1 for u in uploaded if u["ok"]),
            "batch_sec": round(batch_sec, 2),
            "uploads": uploaded,
        }
        batch_reports.append(report)
        (args.out / f"batch{bi}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {"batches": batch_reports, "uploaded_total": len(done)}
    (args.out / "upload_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"batches": len(batch_reports), "uploaded_total": len(done)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
