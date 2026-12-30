"""CLI: ``python -m app.jobs <command>``

  worker            run forever, executing jobs when they are due
  run <job> [...]   run the named job(s) once now (under the lock)
  list              show the registered jobs
  health            print job health as JSON; exit 1 if any job is late
"""

import json
import logging
import sys

from app.core.database import SessionLocal
from app.core.middleware import configure_logging
from app.core.redis import get_redis_client
from app.jobs.definitions import JOBS
from app.jobs.runner import job_health, run_job, worker_loop


def main(argv: list[str]) -> int:
    configure_logging()
    command = argv[0] if argv else "worker"
    redis_client = get_redis_client()

    if command == "list":
        for spec in JOBS.values():
            print(f"{spec.name:32s} every {spec.interval_seconds:>6d}s  {spec.description}")
        return 0
    if command == "worker":
        worker_loop(JOBS, session_factory=SessionLocal, redis_client=redis_client)
        return 0
    if command == "run":
        names = argv[1:] or list(JOBS)
        unknown = [n for n in names if n not in JOBS]
        if unknown:
            print(f"unknown job(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
        failed = False
        for name in names:
            run = run_job(JOBS[name], session_factory=SessionLocal, redis_client=redis_client)
            if run is None:
                print(f"{name}: skipped (another worker holds the lock)")
            else:
                print(f"{name}: {run.status} items={run.items_processed}" + (f" error={run.error}" if run.error else ""))
                failed = failed or run.status == "FAILED"
        return 1 if failed else 0
    if command == "health":
        with SessionLocal() as db:
            report = job_health(db, JOBS)
        print(json.dumps(report, default=str, indent=2))
        return 1 if any(item["is_late"] for item in report) else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    logging.getLogger().setLevel(logging.INFO)
    sys.exit(main(sys.argv[1:]))
