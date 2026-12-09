"""Periodic work.

``run_once`` is called by the thread that ``__init__._start_worker`` starts,
every ``worker_minutes`` (an admin setting whose default is the WORKER_MINUTES
environment variable). It runs in the web process, so it only queues the sync
(jobs.py runs it) and tidies up; the caller logs any failure and tries again
next cycle.
"""
import logging
import time

from flask import Flask

from .models import db

log = logging.getLogger(__name__)


def run_once(app: Flask) -> None:
    with app.app_context():
        started = time.monotonic()
        try:
            touched = _work()
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        finally:
            db.session.remove()
        log.info("background pass: %d things in %.2fs", touched, time.monotonic() - started)


def _work() -> int:
    """Queue a sync of every project, unless one is waiting already, and drop
    backup uploads nobody finished within a day. Returns how many things were
    done, for the log."""
    from pathlib import Path
    from flask import current_app
    from . import chunks, jobs
    data = Path(current_app.config["DATA_DIR"])
    queued = 0
    if jobs.pending("sync") is None:
        jobs.enqueue("sync", {"discover": True}, who="schedule")
        queued = 1
    return queued + chunks.prune(data / "restore")
