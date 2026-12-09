"""Background jobs, run one at a time in a thread of their own.

A sync talks to GitHub and to every project's site, which takes seconds, and
a backup copies everything; neither belongs in a request. A request queues a
job (``enqueue``) and answers at once; this thread does the work and keeps
what happened in the job's log. Gunicorn runs one worker process (see the
Dockerfile), so there is exactly one of these threads.

A job interrupted by a restart is marked failed on the next start rather than
run again: the person who started it can look and try again.
"""
from __future__ import annotations

import json
import logging
import threading
import time

from flask import Flask

from .models import Job, db, utcnow, worker

log = logging.getLogger(__name__)

_wake = threading.Event()
_started = False
_lock = threading.Lock()
_secrets: dict[int, str] = {}   # job id -> passphrase, see enqueue()
JOBS_KEPT = 200                 # finished jobs kept for their logs; older ones go


class JobError(Exception):
    """A failure the person can act on: its text is shown as it is."""


def enqueue(kind: str, payload: dict | None = None, who: str = "", secret: str | None = None,
            project_id: int | None = None) -> Job:
    """Queue a job. ``secret`` (a backup's passphrase) is never stored: it
    waits in memory for its job, and a restart loses it with the job."""
    if not (db.session.new or db.session.dirty or db.session.deleted):
        # A request that has only read so far: end that read, or the insert
        # below can't follow a write the job thread made meanwhile.
        db.session.commit()
    job = Job(kind=kind, project_id=project_id, payload=json.dumps(payload or {}), created_by=who)
    db.session.add(job)
    db.session.flush()
    if secret is not None:
        _secrets[job.id] = secret
    db.session.commit()
    _wake.set()
    return job


def pending(kind: str, project_id: int | None = None) -> Job | None:
    """A job of this kind (and project) that hasn't started yet, so a burst
    of webhooks queues one sync rather than twenty."""
    return Job.query.filter_by(kind=kind, project_id=project_id, status="queued").first()


def start(app: Flask) -> None:
    global _started
    with _lock:
        if _started:
            return
        _started = True
    with app.app_context():
        for job in Job.query.filter_by(status="running"):
            job.status = "failed"
            job.log += "\nInterrupted: the Hub restarted while this job ran. Start it again."
            job.finished_at = utcnow()
        db.session.commit()
    threading.Thread(target=_loop, args=(app,), daemon=True, name="hub-jobs").start()


def _loop(app: Flask) -> None:
    worker.active = True
    while True:
        _wake.wait(timeout=10)
        _wake.clear()
        while True:
            with app.app_context():
                job = Job.query.filter_by(status="queued").order_by(Job.id).first()
                if job is None:
                    break
                run_job(job)
                db.session.remove()


def run_all_queued(app: Flask) -> None:
    """For tests and the CLI: work through the queue in this thread."""
    with app.app_context():
        while True:
            job = Job.query.filter_by(status="queued").order_by(Job.id).first()
            if job is None:
                return
            run_job(job)


LOG_LINES_KEPT = 400   # a chatty job stores its newest lines, the rest is in the server's log


def run_job(job: Job) -> None:
    lines: list[str] = []
    job.status = "running"
    job.started_at = utcnow()
    db.session.commit()
    started = time.monotonic()
    try:
        HANDLERS[job.kind](job, json.loads(job.payload or "{}"), lines)
        job.status = "done"
    except Exception as err:   # every failure ends up in the job's log
        db.session.rollback()
        job = db.session.get(Job, job.id)
        job.status = "failed"
        message = str(err) if isinstance(err, JobError) else f"{type(err).__name__}: {err}"
        lines.append("FAILED: " + message)
        if isinstance(err, JobError):
            log.warning("job %s (%s) failed: %s", job.id, job.kind, message)
        else:
            log.exception("job %s (%s) failed: %s", job.id, job.kind, message)
    lines.append(f"Finished in {time.monotonic() - started:.1f}s.")
    if len(lines) > LOG_LINES_KEPT:
        kept = [f"({len(lines) - LOG_LINES_KEPT} earlier lines left out here; the full output ran anyway.)"]
        kept += lines[-LOG_LINES_KEPT:]
        lines = kept
    job.log = (job.log + "\n" if job.log else "") + "\n".join(lines)
    job.finished_at = utcnow()
    db.session.commit()
    _prune()


def _prune() -> None:
    """Finished jobs past the newest JOBS_KEPT go: a sync every half hour
    would otherwise keep every log forever."""
    cutoff = (Job.query.filter(Job.finished_at.isnot(None)).order_by(Job.id.desc())
              .offset(JOBS_KEPT).with_entities(Job.id).first())
    if cutoff is not None:
        Job.query.filter(Job.id <= cutoff[0], Job.finished_at.isnot(None)).delete()
        db.session.commit()


def handle_backup(job: Job, payload: dict, lines: list) -> None:
    from . import backup
    passphrase = _secrets.pop(job.id, None)
    if passphrase is None:
        raise JobError("The passphrase was lost when the Hub restarted. Start the backup again.")
    backup.create(passphrase, lines, job_id=job.id)


def handle_sync(job: Job, payload: dict, lines: list) -> None:
    from . import sync
    if job.project_id is not None:
        sync.sync_project_id(job.project_id, lines)
    else:
        sync.sync_all(lines, discover=payload.get("discover", True))


def handle_ghost_import(job: Job, payload: dict, lines: list) -> None:
    from . import ghost_import
    ghost_import.run(payload, _secrets.pop(job.id, None), lines, who=job.created_by or "import")


HANDLERS = {
    "backup": handle_backup,
    "sync": handle_sync,
    "ghost_import": handle_ghost_import,
}
