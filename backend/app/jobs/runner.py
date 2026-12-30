"""A small job runner that is safe with several API/worker replicas.

- Each job runs under a Redis lock (``SET NX EX``), so only one replica
  executes it at a time. The "is it due?" check is repeated *after* taking
  the lock, so a replica that was a moment behind cannot run it twice.
- Every execution is recorded in ``job_runs``: that table is the audit
  trail, the lag signal for alerting (``job_health``) and the dead-letter
  record (a failed run keeps its error).
- Jobs process items one at a time and survive a bad item (log + count),
  so one poisoned row cannot stop the queue. A job-level crash is a FAILED
  run and is retried at the next interval.
"""

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import redis
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.time_utils import ensure_aware, utc_now
from app.models.job_run import JobRun

logger = logging.getLogger("saveup.jobs")


@dataclass
class JobContext:
    db: Session
    redis: redis.Redis
    now: datetime


@dataclass(frozen=True)
class JobSpec:
    name: str
    func: Callable[[JobContext], int]
    interval_seconds: int
    description: str = ""

    @property
    def late_after_seconds(self) -> int:
        """Alert when nothing has *succeeded* for three intervals."""
        return self.interval_seconds * 3


_RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end
"""


def _lock_key(name: str) -> str:
    return f"lock:job:{name}"


def _last_run(db: Session, name: str) -> JobRun | None:
    return db.execute(select(JobRun).where(JobRun.job_name == name).order_by(JobRun.started_at.desc()).limit(1)).scalar_one_or_none()


def is_due(db: Session, spec: JobSpec, now: datetime) -> bool:
    last = _last_run(db, spec.name)
    return last is None or ensure_aware(last.started_at) + timedelta(seconds=spec.interval_seconds) <= now


def run_job(
    spec: JobSpec,
    *,
    session_factory: sessionmaker,
    redis_client: redis.Redis,
    only_if_due: bool = False,
    now: datetime | None = None,
) -> JobRun | None:
    """Runs one job under its lock. Returns the recorded run, or None when
    another replica holds the lock (or, with ``only_if_due``, it isn't due).
    """
    token = uuid.uuid4().hex
    if not redis_client.set(_lock_key(spec.name), token, nx=True, ex=settings.job_lock_ttl_seconds):
        return None
    db = session_factory()
    try:
        started = now or utc_now()
        if only_if_due and not is_due(db, spec, started):
            return None
        run = JobRun(job_name=spec.name, status="RUNNING", started_at=started, items_processed=0)
        db.add(run)
        db.commit()
        try:
            run.items_processed = spec.func(JobContext(db=db, redis=redis_client, now=started))
            run.status = "OK"
        except Exception as exc:
            db.rollback()
            logger.exception("job %s failed", spec.name)
            run.status = "FAILED"
            run.error = f"{type(exc).__name__}: {exc}"[:4000]
        run.finished_at = utc_now()
        db.commit()
        db.refresh(run)
        return run
    finally:
        db.close()
        redis_client.eval(_RELEASE_SCRIPT, 1, _lock_key(spec.name), token)


def job_health(db: Session, specs: dict[str, JobSpec], now: datetime | None = None) -> list[dict]:
    """Per-job status for dashboards/alerts: last success, last failure and
    whether the job is running late.
    """
    now = now or utc_now()
    report = []
    for spec in specs.values():
        last_ok = db.execute(
            select(JobRun).where(JobRun.job_name == spec.name, JobRun.status == "OK").order_by(JobRun.started_at.desc()).limit(1)
        ).scalar_one_or_none()
        last_failed = db.execute(
            select(JobRun).where(JobRun.job_name == spec.name, JobRun.status == "FAILED").order_by(JobRun.started_at.desc()).limit(1)
        ).scalar_one_or_none()
        lag = (now - ensure_aware(last_ok.started_at)).total_seconds() if last_ok else None
        report.append(
            {
                "job": spec.name,
                "interval_seconds": spec.interval_seconds,
                "last_ok_at": ensure_aware(last_ok.started_at) if last_ok else None,
                "last_ok_items": last_ok.items_processed if last_ok else None,
                "last_failed_at": ensure_aware(last_failed.started_at) if last_failed else None,
                "last_error": last_failed.error if last_failed else None,
                "lag_seconds": int(lag) if lag is not None else None,
                "is_late": lag is None or lag > spec.late_after_seconds,
            }
        )
    return report


def worker_loop(specs: dict[str, JobSpec], *, session_factory: sessionmaker, redis_client: redis.Redis, poll_seconds: int = 15) -> None:
    """Long-running worker. Run as many as you like: locks keep them honest."""
    logger.info("worker started with jobs: %s", ", ".join(specs))
    while True:
        for spec in specs.values():
            try:
                run_job(spec, session_factory=session_factory, redis_client=redis_client, only_if_due=True)
            except Exception:
                logger.exception("runner error for %s", spec.name)
        time.sleep(poll_seconds)
