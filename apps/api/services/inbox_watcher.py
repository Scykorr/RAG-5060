"""L1h: watch IMPORT_INBOX for new/changed files → folder_import → processed/failed."""

from __future__ import annotations

import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger()

_STOP = threading.Event()
_THREAD: threading.Thread | None = None
_STATE: dict[str, Any] = {
    "enabled": False,
    "running": False,
    "last_scan_at": None,
    "queued": 0,
    "processed": 0,
    "failed": 0,
    "skipped": 0,
    "last_error": None,
}


def watcher_state() -> dict[str, Any]:
    return dict(_STATE)


def _move(src: Path, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        dest = dest_dir / f"{src.stem}-{uuid.uuid4().hex[:8]}{src.suffix}"
    shutil.move(str(src), str(dest))
    return dest


def _scan_once() -> None:
    from apps.api.db import SessionLocal
    from apps.api.models import TenantMembership, User
    from apps.api.services import folder_import as folder_svc
    from apps.api.services.folder_import import _run_batch
    from apps.api.settings import get_settings

    settings = get_settings()
    root = Path(settings.import_inbox).resolve()
    root.mkdir(parents=True, exist_ok=True)
    processed = root / "processed"
    failed = root / "failed"
    processed.mkdir(parents=True, exist_ok=True)
    failed.mkdir(parents=True, exist_ok=True)

    st = folder_svc.import_state()
    if st.get("running"):
        return

    from apps.api.services.inbox_filter import inbox_path_allowed

    files: list[Path] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        try:
            rel_parts = p.relative_to(root).parts
        except ValueError:
            continue
        if rel_parts and rel_parts[0] in {"processed", "failed"}:
            continue
        if not inbox_path_allowed(p, root=root):
            continue
        if p.suffix.lower() not in {".txt", ".pdf", ".docx", ".md"}:
            continue
        files.append(p)

    _STATE["queued"] = len(files)
    _STATE["last_scan_at"] = time.time()
    if not files:
        return

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.login == (settings.admin_login or "admin")).first()
        mem = (
            db.query(TenantMembership).filter(TenantMembership.user_id == user.id).first()
            if user
            else None
        )
        if not user or not mem:
            _STATE["last_error"] = "admin/tenant missing"
            return
        tenant_id = mem.tenant_id
        owner_id = user.id
    finally:
        db.close()

    by_cat: dict[str, list[Path]] = {}
    for f in files:
        rel = f.relative_to(root)
        cat = rel.parts[0] if len(rel.parts) > 1 else ""
        by_cat.setdefault(cat, []).append(f)

    for cat, group in by_cat.items():
        if folder_svc.import_state().get("running"):
            break
        pack = {"prefix": f"{cat}_" if cat else "", "category": cat or None}
        batch_id = uuid.uuid4().hex[:12]
        try:
            _run_batch(
                tenant_id=tenant_id,
                owner_id=owner_id,
                files=group,
                skip_existing=True,
                batch_id=batch_id,
                pack=pack,
            )
        except Exception as exc:  # noqa: BLE001
            _STATE["last_error"] = f"{type(exc).__name__}: {exc}"
            log.warning("inbox_watch_batch_failed", error=type(exc).__name__)
            for f in group:
                if f.exists():
                    try:
                        (failed / f"{f.name}.error.txt").write_text(
                            f"{type(exc).__name__}: {exc}\n", encoding="utf-8"
                        )
                        _move(f, failed)
                        _STATE["failed"] = int(_STATE["failed"]) + 1
                    except Exception:  # noqa: BLE001
                        pass
            continue

        items = {it.get("path"): it for it in (folder_svc.import_state().get("items") or [])}
        for f in group:
            if not f.exists():
                continue
            rel = f.relative_to(root).as_posix()
            it = items.get(rel) or {}
            status = it.get("status")
            try:
                if status in {"ok", "skipped"}:
                    _move(f, processed)
                    key = "processed" if status == "ok" else "skipped"
                    _STATE[key] = int(_STATE[key]) + 1
                else:
                    err = it.get("error") or "import failed"
                    (failed / f"{f.name}.error.txt").write_text(str(err) + "\n", encoding="utf-8")
                    _move(f, failed)
                    _STATE["failed"] = int(_STATE["failed"]) + 1
            except Exception as exc:  # noqa: BLE001
                _STATE["last_error"] = f"{type(exc).__name__}: {exc}"


def _loop(interval_sec: float) -> None:
    _STATE["enabled"] = True
    _STATE["running"] = True
    log.info("inbox_watcher_started", interval_sec=interval_sec)
    while not _STOP.is_set():
        try:
            _scan_once()
        except Exception as exc:  # noqa: BLE001
            _STATE["last_error"] = f"{type(exc).__name__}: {exc}"
            log.warning("inbox_watcher_error", error=type(exc).__name__)
        _STOP.wait(interval_sec)
    _STATE["running"] = False
    log.info("inbox_watcher_stopped")


def start_inbox_watcher(*, interval_sec: float = 15.0) -> None:
    global _THREAD
    if os.environ.get("INBOX_WATCH", "1").strip().lower() in {"0", "false", "no"}:
        _STATE["enabled"] = False
        return
    if _THREAD and _THREAD.is_alive():
        return
    _STOP.clear()
    _THREAD = threading.Thread(target=_loop, args=(interval_sec,), name="inbox-watcher", daemon=True)
    _THREAD.start()


def stop_inbox_watcher() -> None:
    _STOP.set()
