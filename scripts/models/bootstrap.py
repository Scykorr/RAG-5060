"""Pick and fetch GGUF weights for missing fastagg roles. Stdlib only.

Reads configs/models.yaml, hardware (RAM/VRAM + /fastagg/health), downloads with
resume + sha256 into RAG_MODELS_DIR, then POST /fastagg/roles when the contract
allows. Does not modify fastagg source.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_manifest(path: Path) -> dict[str, list[dict]]:
    """Minimal YAML reader for this catalog (maps of lists of flat maps)."""

    roles: dict[str, list[dict]] = {}
    role = None
    cur: dict | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith(" ") and line.endswith(":"):
            role = line[:-1].strip()
            roles.setdefault(role, [])
            cur = None
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            cur = {}
            if role:
                roles[role].append(cur)
            body = stripped[2:]
            if ":" in body:
                k, v = body.split(":", 1)
                cur[k.strip()] = _coerce(v.strip())
            continue
        if cur is not None and ":" in stripped:
            k, v = stripped.split(":", 1)
            cur[k.strip()] = _coerce(v.strip())
    return roles


def _coerce(value: str):
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if value == "":
        return ""
    if value.isdigit():
        return int(value)
    return value


def _ram_total_mb() -> int | None:
    if sys.platform == "win32":
        try:
            import ctypes

            class Stat(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = Stat()
            stat.dwLength = ctypes.sizeof(Stat)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return int(stat.ullTotalPhys // (1024 * 1024))
        except Exception:
            return None
    try:
        page = os.sysconf("SC_PAGE_SIZE")
        avail = os.sysconf("SC_AVPHYS_PAGES")
        return int(page * avail // (1024 * 1024))
    except Exception:
        return None


def _vram_free_mb() -> int | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.check_output(
            [exe, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            text=True,
            timeout=8,
        )
        nums = []
        for line in out.splitlines():
            line = line.strip()
            if line.isdigit():
                nums.append(int(line))
        return max(nums) if nums else None
    except Exception:
        return None


def _health(base: str) -> dict:
    url = base.rstrip("/") + "/api/health"
    try:
        with urllib.request.urlopen(url, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)[:200], "roles": {}}


def _fits(cand: dict, ram_mb: int | None, vram_mb: int | None) -> bool:
    need_ram = int(cand.get("min_ram_mb") or 0)
    need_vram = int(cand.get("min_vram_mb") or 0)
    if ram_mb is not None and ram_mb < need_ram:
        return False
    if vram_mb is not None and need_vram and vram_mb < need_vram:
        return False
    if vram_mb is None and need_vram > 0 and ram_mb is not None and ram_mb < need_ram + need_vram:
        return False
    return True


def _pick(cands: list[dict], ram_mb: int | None, vram_mb: int | None, *, prefer_id: str | None = None) -> dict | None:
    ok = [c for c in cands if _fits(c, ram_mb, vram_mb)]
    if prefer_id:
        for c in ok:
            if str(c.get("id") or "") == prefer_id or str(c.get("file") or "") == prefer_id:
                return c
    return ok[-1] if ok else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            blob = fh.read(1024 * 1024)
            if not blob:
                break
            h.update(blob)
    return h.hexdigest()


def _download(url: str, dest: Path, expected: int | None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".partial")
    existing = tmp.stat().st_size if tmp.exists() else 0
    headers = {}
    if existing:
        headers["Range"] = f"bytes={existing}-"
    req = urllib.request.Request(url, headers=headers)
    try:
        resp = urllib.request.urlopen(req, timeout=120)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and dest.exists():
            return
        raise
    mode = "ab" if existing and resp.status == 206 else "wb"
    if mode == "wb" and tmp.exists():
        tmp.unlink()
    with tmp.open(mode) as out, resp:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    if expected and tmp.stat().st_size != int(expected):
        raise RuntimeError(f"size {tmp.stat().st_size} != {expected} for {dest.name}")
    tmp.replace(dest)


def _models_dir() -> Path:
    for key in ("RAG_MODELS_DIR", "FASTAGG_MODELS_DIR"):
        raw = os.environ.get(key)
        if raw:
            return Path(raw)
    home = os.environ.get("FASTAGG_HOME")
    if home:
        return Path(home) / "user-data" / "models"
    return ROOT / "data" / "models"


def _mirror_hit(name: str) -> Path | None:
    mirror = os.environ.get("RAG_MODELS_MIRROR")
    if not mirror:
        return None
    path = Path(mirror) / name
    return path if path.is_file() else None


def _assign(base: str, role: str, model_path: Path) -> tuple[bool, str]:
    payload = json.dumps(
        {"role": role if role != "reranker" else "rerank", "node_id": "", "model_path": str(model_path)}
    ).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + "/fastagg/roles",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return True, resp.read().decode("utf-8", errors="replace")[:500]
    except Exception as exc:
        body = getattr(exc, "read", lambda: b"")()
        detail = body.decode("utf-8", errors="replace")[:400] if body else str(exc)
        hint = (
            f"POST {base.rstrip('/')}/fastagg/roles "
            f'{{"role":"{role if role != "reranker" else "rerank"}","model_path":"{model_path}"}}'
        )
        return False, f"{detail}\nInstruction: {hint}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default=str(ROOT / "configs" / "models.yaml"))
    parser.add_argument("--fastagg", default=os.environ.get("FASTAGG_URL") or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11435")
    parser.add_argument("--report", default="")
    parser.add_argument("--roles", default="embedding", help="comma list; reranker optional")
    parser.add_argument("--prefer", default="", help="prefer candidate id or filename within the role list")
    parser.add_argument(
        "--ensure-file",
        action="store_true",
        help="download preferred/missing files even when the live role is already available",
    )
    args = parser.parse_args()

    manifest = _load_manifest(Path(args.manifest))
    health = _health(args.fastagg)
    if not isinstance(health.get("roles"), dict):
        # Fallback for coordinators that only expose /fastagg/health
        try:
            with urllib.request.urlopen(args.fastagg.rstrip("/") + "/fastagg/health", timeout=8) as resp:
                health = json.loads(resp.read().decode("utf-8"))
        except Exception:
            pass
    roles = (health.get("roles") or {}) if isinstance(health, dict) else {}
    ram = _ram_total_mb()
    vram = _vram_free_mb()
    folder = _models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    report = {
        "fastagg": args.fastagg,
        "reachable": "error" not in health,
        "ram_total_mb": ram,
        "vram_free_mb": vram,
        "models_dir": str(folder),
        "actions": [],
    }
    wanted = [r.strip() for r in args.roles.split(",") if r.strip()]
    for role in wanted:
        live = roles.get("reranker" if role == "reranker" else role) or roles.get(role) or {}
        if role == "reranker":
            live = roles.get("reranker") or roles.get("rerank") or {}
        if live.get("available") and not args.ensure_file and not args.prefer:
            report["actions"].append({"role": role, "status": "already_available"})
            continue
        cands = manifest.get(role) or []
        llm_up = bool((roles.get("llm") or {}).get("available"))
        # Reserve VRAM for the LLM only while that role is actually loaded.
        vram_for_aux = vram
        if role != "llm" and llm_up and vram is not None:
            vram_for_aux = max(0, vram - 3500)
        prefer = args.prefer.strip() or None
        # Second LLM: if a heavier file is already on disk, prefer a missing lighter candidate.
        if role == "llm" and not prefer:
            present = {p.name for p in folder.glob("*.gguf")}
            missing_light = [
                c
                for c in cands
                if _fits(c, ram, vram) and str(c.get("file")) not in present
            ]
            if missing_light and any(str(c.get("file")) in present for c in cands):
                prefer = str(missing_light[0].get("id") or missing_light[0].get("file"))
        picked = _pick(cands, ram, vram_for_aux if role != "llm" else vram, prefer_id=prefer)
        if not picked:
            report["actions"].append(
                {
                    "role": role,
                    "status": "degraded",
                    "reason": "no candidate fits RAM/VRAM or catalog empty",
                    "how": "Add a GGUF under RAG_MODELS_DIR or lower min_vram_mb after measuring the machine.",
                }
            )
            continue
        dest = folder / str(picked["file"])
        if dest.is_file() and (not picked.get("bytes") or dest.stat().st_size == int(picked["bytes"])):
            report["actions"].append({"role": role, "status": "cached", "path": str(dest), "id": picked.get("id")})
        else:
            mirror = _mirror_hit(str(picked["file"]))
            try:
                if mirror:
                    shutil.copy2(mirror, dest)
                    src = "mirror"
                else:
                    url = f"https://huggingface.co/{picked['repo']}/resolve/main/{picked['file']}"
                    _download(url, dest, int(picked["bytes"]) if picked.get("bytes") else None)
                    src = url
            except Exception as exc:
                report["actions"].append(
                    {
                        "role": role,
                        "status": "degraded",
                        "reason": f"download failed: {type(exc).__name__}: {exc}",
                        "how": "Place the GGUF in RAG_MODELS_DIR or RAG_MODELS_MIRROR and rerun bootstrap. RAG stays lexical.",
                    }
                )
                continue
            expect = str(picked.get("sha256") or "")
            if expect:
                digest = _sha256(dest)
                if digest.lower() != expect.lower():
                    dest.unlink(missing_ok=True)
                    report["actions"].append(
                        {
                            "role": role,
                            "status": "degraded",
                            "reason": f"sha256 mismatch got {digest}",
                            "how": "Check configs/models.yaml sha256 against the publisher.",
                        }
                    )
                    continue
            report["actions"].append({"role": role, "status": "downloaded", "src": src, "path": str(dest), "id": picked.get("id")})
        if role == "llm":
            report["actions"][-1]["note"] = "LLM file ready; start it from the fastagg dashboard (bootstrap does not switch the cluster)."
            continue
        ok, detail = _assign(args.fastagg, role, dest)
        report["actions"][-1]["registered"] = ok
        report["actions"][-1]["register_detail"] = detail

    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(text, encoding="utf-8")
    failed = any(a.get("status") == "degraded" for a in report["actions"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
