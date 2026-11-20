"""In-memory background jobs with live progress for the Excel import endpoints.

The deployment runs a single uvicorn worker (see deploy/DEPLOYMENT.md), so keeping the
job registry in process memory is safe and needs no extra infrastructure. Each job runs
in a daemon thread with its own DB session and reports progress per parsed/applied row;
the UI polls ``GET …/jobs/{id}`` to show a percentage, elapsed time and ETA.

Progress weights: preview jobs are pure parsing (0→100%). Apply jobs reserve the first
30% for parsing and the rest for writing rows. Percentages never move backwards.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any, Callable, Dict, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session, sessionmaker

log = logging.getLogger(__name__)

_JOB_TTL_SECONDS = 30 * 60
_MAX_JOBS = 24
_LOCK = threading.RLock()
_JOBS: Dict[str, Dict[str, Any]] = {}

_PARSE_WEIGHT = 0.30
_APPLY_WEIGHT = 0.70


class JobNotFound(Exception):
    """Raised when a job id is unknown or belongs to another user/company."""


def factory_for(db: Session):
    """Session factory on the same bind as the request session (prod engine or test DB).

    The request session itself is closed when the request ends, so the background thread
    must create its own sessions from the engine/connection bind.
    """
    return sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False)


def _prune_locked(now: float) -> None:
    stale = [jid for jid, job in _JOBS.items() if job.get("finished_at") and now - job["finished_at"] > _JOB_TTL_SECONDS]
    for jid in stale:
        _JOBS.pop(jid, None)
    if len(_JOBS) > _MAX_JOBS:
        finished = sorted(
            (jid for jid, job in _JOBS.items() if job.get("finished_at")),
            key=lambda jid: _JOBS[jid]["finished_at"],  # type: ignore[arg-type]
        )
        for jid in finished[: len(_JOBS) - _MAX_JOBS]:
            _JOBS.pop(jid, None)


def create_job(*, company_id: int, user_id: int, mode: str = "preview", label: str = "") -> str:
    """Register a queued job and return its id."""
    job_id = uuid.uuid4().hex
    now = time.time()
    with _LOCK:
        _prune_locked(now)
        _JOBS[job_id] = {
            "id": job_id,
            "company_id": company_id,
            "user_id": user_id,
            "mode": mode,
            "label": label,
            "status": "queued",
            "phase": "queued",
            "pct": 0.0,
            "done": 0,
            "total": 0,
            "eta_seconds": None,
            "started_at": now,
            "started_mono": time.monotonic(),
            "finished_at": None,
            "result": None,
            "error": None,
            "_samples": [],
        }
    return job_id


def _set(job_id: str, **fields: Any) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job.update(fields)


class Progress:
    """Callable passed to the import functions: ``progress(done, total, phase)``."""

    def __init__(self, job_id: str, *, mode: str):
        self.job_id = job_id
        self.apply_mode = mode == "apply"

    def __call__(self, done: int, total: int, phase: str = "parse") -> None:
        done = max(0, int(done))
        total = max(0, int(total))
        frac = 1.0 if total <= 0 else min(done / total, 1.0)
        if not self.apply_mode:
            pct = 100.0 * frac
        elif phase == "apply":
            pct = 100.0 * (_PARSE_WEIGHT + _APPLY_WEIGHT * frac)
        else:
            pct = 100.0 * _PARSE_WEIGHT * frac

        now = time.monotonic()
        with _LOCK:
            job = _JOBS.get(self.job_id)
            if job is None:
                return
            # Never let the bar go backwards (phases can briefly overlap).
            pct = max(pct, float(job.get("pct") or 0.0))
            samples = job.setdefault("_samples", [])
            samples.append((now, pct))
            if len(samples) > 12:
                del samples[:-12]
            eta = job.get("eta_seconds")
            if len(samples) >= 2:
                (t0, p0) = samples[0]
                dt = now - t0
                if dt >= 0.4 and pct > p0:
                    rate = (pct - p0) / dt  # percent per second
                    if rate > 0:
                        eta = max(0, int(round((100.0 - pct) / rate)))
            job.update(
                status="running",
                phase=phase,
                pct=round(pct, 1),
                done=done,
                total=total,
                eta_seconds=eta if pct < 100 else 0,
            )


def run_job(job_id: str, target: Callable[[], Any]) -> None:
    """Run ``target`` in a daemon thread and record its result or error."""

    def _runner() -> None:
        _set(job_id, status="running", phase="starting", started_mono=time.monotonic())
        try:
            result = target()
        except HTTPException as exc:  # business/validation errors reach the UI verbatim
            detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
            _finish(job_id, error=detail)
        except JobNotFound as exc:
            _finish(job_id, error=str(exc))
        except Exception:  # pragma: no cover - defensive
            log.exception("import job %s failed", job_id)
            _finish(job_id, error="تعذّر إتمام الاستيراد — راجع السجل وحاول مرة أخرى")
        else:
            _finish(job_id, result=result)

    threading.Thread(target=_runner, name=f"import-job-{job_id[:8]}", daemon=True).start()


def _finish(job_id: str, *, result: Any = None, error: Optional[str] = None) -> None:
    now = time.time()
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job.update(
            status="error" if error else "done",
            phase="error" if error else "done",
            pct=job.get("pct", 0.0) if error else 100.0,
            result=None if error else result,
            error=error,
            eta_seconds=0,
            finished_at=now,
        )


def snapshot(job_id: str, *, company_id: int, user_id: int) -> Dict[str, Any]:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None or job["company_id"] != company_id or job["user_id"] != user_id:
            raise JobNotFound(job_id)
        started = job.get("started_mono") or time.monotonic()
        elapsed = (job["finished_at"] - job["started_at"]) if job.get("finished_at") else (time.monotonic() - started)
        return {
            "job_id": job["id"],
            "status": job["status"],
            "phase": job.get("phase"),
            "label": job.get("label") or "",
            "pct": job.get("pct") or 0,
            "done": job.get("done") or 0,
            "total": job.get("total") or 0,
            "eta_seconds": job.get("eta_seconds"),
            "elapsed_seconds": max(0, int(round(elapsed))),
            "result": job.get("result"),
            "error": job.get("error"),
        }
