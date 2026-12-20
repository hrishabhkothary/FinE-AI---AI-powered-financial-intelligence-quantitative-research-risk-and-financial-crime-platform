"""Minimal background task runner for long operations (downloads, ingestion, training, detection runs).

* One "heavy" task at a time (memory protection on 8 GB machines); a second request gets HTTP 409.
* Results are kept in memory for the most recent 100 tasks (status is also persisted by the
  services themselves: ingestion jobs, detection runs, model versions).
* ``sync=True`` runs inline (used by the CLI and tests).
"""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from collections import OrderedDict

from flask import current_app, g

from ..extensions import db
from ..utilities.http import ApiError

_TASKS: "OrderedDict[str, dict]" = OrderedDict()
_LOCK = threading.Lock()
_HEAVY = threading.Semaphore(1)
MAX_TASKS = 100


def _store(tid: str, **kw) -> None:
    with _LOCK:
        _TASKS.setdefault(tid, {}).update(kw)
        while len(_TASKS) > MAX_TASKS:
            _TASKS.popitem(last=False)


def submit(kind: str, fn, *args, user=None, heavy: bool = True, sync: bool = False, **kwargs) -> dict:
    """Run ``fn(*args, **kwargs)``; returns {'task_id', 'status', 'result'?}."""
    tid = uuid.uuid4().hex[:16]
    if sync:
        result = fn(*args, **kwargs)
        _store(tid, kind=kind, status="completed", result=result, started=time.time(), finished=time.time())
        return {"task_id": tid, "status": "completed", "result": result}
    if heavy and not _HEAVY.acquire(blocking=False):
        raise ApiError("Another heavy task (download, training or detection run) is running. Please wait for it to finish.",
                       409, "busy")
    app = current_app._get_current_object()
    uid = getattr(user, "id", None)
    _store(tid, kind=kind, status="running", started=time.time(), user_id=uid)

    def runner():
        try:
            with app.app_context():
                from ..models import User

                u = db.session.get(User, uid) if uid else None
                g.task_user = u
                call_args = [u if a is user and user is not None else a for a in args]
                result = fn(*call_args, **kwargs)
                _store(tid, status="completed", result=result, finished=time.time())
        except ApiError as exc:
            _store(tid, status="failed", error=exc.message, code=exc.code, finished=time.time())
        except Exception as exc:  # recorded and surfaced to the UI; full trace goes to the log
            app.logger.error("background task %s failed: %s", kind, traceback.format_exc())
            _store(tid, status="failed", error=f"{type(exc).__name__}: {exc}", finished=time.time())
        finally:
            try:
                with app.app_context():
                    db.session.remove()
            except Exception:
                pass
            if heavy:
                _HEAVY.release()

    threading.Thread(target=runner, name=f"fine-task-{kind}", daemon=True).start()
    return {"task_id": tid, "status": "running"}


def get(tid: str) -> dict:
    with _LOCK:
        t = _TASKS.get(tid)
        if t is None:
            raise ApiError("Unknown or expired task id.", 404, "not_found")
        out = {k: v for k, v in t.items() if k != "user_id"}
    out["task_id"] = tid
    if "started" in out:
        out["elapsed_seconds"] = round((out.get("finished") or time.time()) - out["started"], 1)
    return out
