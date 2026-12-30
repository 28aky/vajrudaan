"""Where plan runs are executed.

Two modes, chosen by ``VHOT_REDIS_URL``:

* not set  -> in-process: the web server plans the run itself after replying. Good for one
  user on one machine. A run still unfinished when the server stops is marked failed at
  the next start.
* set      -> Redis queue (RQ): the web server only queues the run; one or more
  ``vhot worker`` processes plan it. Long CP-SAT runs then never slow the web server, and
  a server restart does not lose queued work.

Only the run id and solver settings travel through Redis. Each worker reads the settings
folder and database it was started with (``--config``, ``VHOT_DB_URL``); a run whose
settings differ from the ones it was requested with fails with a clear message.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from vhot.config import load_config
from vhot.cpsat import SolverSettings
from vhot.db import database_url, make_engine, make_sessionmaker
from vhot.store import execute_run, fail_run

QUEUE_NAME = "vhot-plans"
DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config"
DEFAULT_JOB_TIMEOUT_S = 2 * 3600       # a whole-season CP-SAT run takes minutes, not hours
FINISHED_JOB_KEEP_S = 24 * 3600
FAILED_JOB_KEEP_S = 7 * 24 * 3600


class QueueUnavailable(Exception):
    """The job queue cannot be reached."""


def redis_url() -> str | None:
    return os.environ.get("VHOT_REDIS_URL") or None


def job_timeout_s() -> int:
    return int(os.environ.get("VHOT_JOB_TIMEOUT", DEFAULT_JOB_TIMEOUT_S))


def job_id(run_id: int) -> str:
    return f"vhot-plan-{run_id}"


# ---- worker side ---------------------------------------------------------------------

@dataclass
class _WorkerSetup:
    config_dir: Path = DEFAULT_CONFIG
    db_url: str | None = None          # None -> VHOT_DB_URL or the default SQLite file


_worker = _WorkerSetup()


def configure_worker(config_dir: Path | str | None = None, db_url: str | None = None) -> None:
    """Settings folder and database this process uses when it runs queued plans."""
    _worker.config_dir = Path(config_dir) if config_dir else DEFAULT_CONFIG
    _worker.db_url = db_url


def run_plan(run_id: int, solver: dict[str, Any]) -> str:
    """RQ job: plan one run. Returns the run's final status."""
    url = _worker.db_url or database_url()
    engine = make_engine(url)
    try:
        with make_sessionmaker(engine)() as session:
            cfg, report = load_config(_worker.config_dir)
            if cfg is None or not report.ok:
                fail_run(session, run_id, "the worker's settings folder has errors")
                return "failed"
            return execute_run(session, run_id, cfg, SolverSettings(**solver)).status
    finally:
        engine.dispose()


# ---- web-server side -----------------------------------------------------------------

class InProcessQueue:
    mode = "in-process"

    def __init__(self, execute: Callable[[int], None]):
        self._execute = execute

    def submit(self, run_id: int, solver: SolverSettings, later: Callable[..., None]) -> None:
        later(self._execute, run_id)

    def lost(self, run_id: int) -> str | None:
        return None                     # interrupted runs are handled at server start

    def health(self) -> dict[str, Any]:
        return {"mode": self.mode, "ok": True, "workers": None, "waiting": None}


class RedisQueue:
    mode = "redis"

    def __init__(self, url: str):
        from redis import Redis
        from rq import Queue

        self.url = url
        self.connection = Redis.from_url(url, socket_connect_timeout=3, socket_timeout=10)
        self.queue = Queue(QUEUE_NAME, connection=self.connection)

    def submit(self, run_id: int, solver: SolverSettings, later: Callable[..., None]) -> None:
        from redis.exceptions import RedisError

        try:
            self.queue.enqueue_call(
                run_plan, args=(run_id, asdict(solver)), job_id=job_id(run_id),
                timeout=job_timeout_s(), result_ttl=FINISHED_JOB_KEEP_S,
                failure_ttl=FAILED_JOB_KEEP_S, description=f"VAJR UDAAN plan run {run_id}")
        except RedisError as exc:
            raise QueueUnavailable(f"the job queue cannot be reached ({type(exc).__name__})") from exc

    def lost(self, run_id: int) -> str | None:
        """Why an unfinished run will never finish, or None if its job is still alive."""
        from redis.exceptions import RedisError
        from rq.exceptions import NoSuchJobError
        from rq.job import Job

        try:
            job = Job.fetch(job_id(run_id), connection=self.connection)
            status = job.get_status(refresh=True)
        except NoSuchJobError:
            return "its job is no longer in the queue (Redis was cleared or restarted)"
        except RedisError:
            return None                 # cannot tell now; ask again later
        state = getattr(status, "value", status)
        if state in ("queued", "started", "deferred", "scheduled", None):
            return None
        if state == "failed":
            return "the worker stopped with an error: " + _last_error_line(job)
        if state == "finished":
            return "the worker finished without updating this plan (is it using the same database?)"
        return f"its job was {state}"

    def health(self) -> dict[str, Any]:
        from redis.exceptions import RedisError
        from rq import Worker

        try:
            self.connection.ping()
            workers = sum(1 for w in Worker.all(connection=self.connection)
                          if QUEUE_NAME in w.queue_names())
            return {"mode": self.mode, "ok": True, "workers": workers, "waiting": self.queue.count}
        except RedisError as exc:
            return {"mode": self.mode, "ok": False, "workers": 0, "waiting": None,
                    "error": f"cannot reach the job queue ({type(exc).__name__})"}


def _last_error_line(job: Any) -> str:
    text = ""
    try:
        result = job.latest_result()
        text = (getattr(result, "exc_string", None) or "") if result else ""
    except Exception:  # noqa: BLE001 - older RQ or expired result; fall back below
        pass
    text = text or getattr(job, "exc_info", None) or ""
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    return lines[-1][:300] if lines else "no details kept"


def run_worker(url: str, burst: bool = False) -> bool:
    """Run an RQ worker on the plan queue (blocks). ``burst`` stops when the queue is empty."""
    from redis import Redis
    from rq import Worker

    connection = Redis.from_url(url)
    worker = Worker([QUEUE_NAME], connection=connection)
    return worker.work(burst=burst)
