#!/usr/bin/env python3
"""Pre-upload validation for data/corpus/ru_classic (stdlib)."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=ROOT / "data" / "corpus" / "ru_classic")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--chunk-chars", type=int, default=1400)
    args = ap.parse_args()

    metas = sorted(args.root.rglob("*.meta.json"))
    texts = {p.with_suffix("").with_suffix(".txt") if False else p.with_name(p.name.replace(".meta.json", ".txt")) for p in metas}
    rows = []
    by_author: Counter[str] = Counter()
    sha_map: dict[str, list[str]] = defaultdict(list)
    title_map: dict[tuple[str, str], list[str]] = defaultdict(list)
    short: list[str] = []
    empty: list[str] = []
    total_chars = 0

    for meta_path in metas:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        txt_path = meta_path.with_name(meta_path.name.replace(".meta.json", ".txt"))
        text = txt_path.read_text(encoding="utf-8") if txt_path.exists() else ""
        body = re.sub(r"^#.*$", "", text, flags=re.M).strip()
        n = len(body)
        total_chars += n
        author = meta.get("author") or "?"
        title = meta.get("title") or "?"
        sha = meta.get("sha256") or ""
        by_author[author] += 1
        sha_map[sha].append(f"{author}/{title}")
        title_map[(author, title)].append(str(meta_path))
        if n == 0:
            empty.append(f"{author}/{title}")
        elif n < 200:
            short.append(f"{author}/{title} ({n})")
        rows.append({"author": author, "title": title, "chars": n, "sha256": sha, "path": str(txt_path)})

    dup_sha = {k: v for k, v in sha_map.items() if k and len(v) > 1}
    dup_title = {f"{a}|{t}": v for (a, t), v in title_map.items() if len(v) > 1}
    est_chunks = sum(max(1, (r["chars"] + args.chunk_chars - 1) // args.chunk_chars) for r in rows)

    report = {
        "docs": len(rows),
        "by_author": dict(by_author),
        "total_chars": total_chars,
        "est_chunks_target_1400": est_chunks,
        "empty": empty,
        "short_lt_200": short,
        "dup_sha256": dup_sha,
        "dup_author_title": dup_title,
        "ok": len(rows) == 100 and not empty and not dup_sha and not dup_title,
    }
    out = args.out or (args.root / "_validate.json")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
