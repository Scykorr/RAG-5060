#!/usr/bin/env python3
"""Measure PG/Qdrant index state via docker compose exec (stdlib wrapper)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(cmd: list[str]) -> str:
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError(p.stderr or p.stdout)
    return p.stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    compose = [
        "docker",
        "compose",
        "-f",
        "docker-compose.yml",
        "-f",
        "docker-compose.override.yml",
        "-f",
        "docker-compose.fastagg.yml",
    ]
    pg = run(
        compose
        + [
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "rag",
            "-d",
            "rag",
            "-t",
            "-A",
            "-c",
            "SELECT json_build_object("
            "'docs', (SELECT count(*) FROM documents),"
            "'chunks', (SELECT count(*) FROM chunks),"
            "'versions', (SELECT count(*) FROM document_versions),"
            "'classic_docs', (SELECT count(*) FROM document_versions dv WHERE dv.original_name LIKE 'classic\\_%')"
            ");",
        ]
    )
    qpy = r"""
from qdrant_client import QdrantClient
import json
c=QdrantClient('http://qdrant:6333', timeout=10)
names={x.name for x in c.get_collections().collections}
out={'collection':'chunks_v1','exists':'chunks_v1' in names}
if 'chunks_v1' in names:
  info=c.get_collection('chunks_v1')
  out['points']=info.points_count
  out['dim']=info.config.params.vectors.size
  # sample up to 200 points for zero ratio
  zero=0; seen=0; nxt=None
  while seen<200:
    pts,nxt=c.scroll('chunks_v1', limit=50, offset=nxt, with_vectors=True, with_payload=True)
    if not pts: break
    for p in pts:
      v=p.vector
      if isinstance(v,dict): v=next(iter(v.values()))
      seen+=1
      if not v or all(abs(float(x))<=1e-9 for x in v[:32]):
        zero+=1
      if seen>=200: break
    if nxt is None: break
  out['sample']=seen
  out['zero_in_sample']=zero
  out['zero_ratio']= (zero/seen) if seen else None
print(json.dumps(out, ensure_ascii=False))
"""
    qd = run(compose + ["exec", "-T", "api", "python", "-c", qpy])
    report = {"postgres": json.loads(pg), "qdrant": json.loads(qd)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
