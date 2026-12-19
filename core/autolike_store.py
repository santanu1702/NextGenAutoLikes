"""
core/autolike_store.py — persistent daily-autolike jobs and their run history.

Stored as ONE JSON document in the existing database (table `settings`, key
`autolike_jobs`):

    {"next_position": 3,
     "jobs": {"1234567890": {"uid": "...", "region": "IND", "target": 100,
              "assigned_to": 123456789 | null, "added_by": "Owner", "position": 1,
              "time": "04:00", "start_date": "2026-12-20", "last_run_date": "2026-12-20",
              "last_status": "success", "attempts_today": 1, "next_attempt_at": null,
              "history": [...]}}}

Daily-run state machine (all times IST):
  due        = today >= start_date, not yet finished today, now >= slot, and any
               retry/lease time has passed
  begin      = counts the attempt and takes a lease (so a crash or a restart in the
               middle of an API call cannot trigger an immediate second call)
  finish     = success | partial | failed  -> done for the day (last_run_date = today)
               error -> retry after AUTOLIKE_RETRY_DELAYS, until attempts are used up
"""
import asyncio
import copy
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import config
from core.jsondoc import JsonDoc
from database import Database, db as _default_db
from utils.timeutils import IST, slot_for

log = logging.getLogger("FFLike.autolike")
KEY = "autolike_jobs"
HISTORY_LIMIT = 30
LEASE_SECONDS = 600
DONE = ("success", "partial", "failed")           # statuses that finish a day


@dataclass
class AddResult:
    job: dict
    created: bool


def _valid(job) -> bool:
    return isinstance(job, dict) and isinstance(job.get("uid"), str) and isinstance(job.get("region"), str)


def max_attempts() -> int:
    return 1 + len(config.AUTOLIKE_RETRY_DELAYS)


def _today(now: datetime) -> str:
    return now.astimezone(IST).date().isoformat()


def is_due(job: dict, now: datetime) -> bool:
    today = _today(now)
    if str(job.get("start_date") or today) > today:
        return False
    if job.get("last_run_date") == today:
        return False
    if now < slot_for(now, job.get("time") or config.AUTOLIKE_TIME):
        return False
    nxt = job.get("next_attempt_at")
    return not (nxt and now.timestamp() < nxt)


class AutolikeStore:
    def __init__(self, database: Database | None = None):
        self._db = database or _default_db
        self._doc = JsonDoc(self._db, KEY, lambda cfg: isinstance(cfg.get("jobs", {}), dict))
        self._lock = asyncio.Lock()

    # ── reads ────────────────────────────────────────────────────────────────
    async def list_jobs(self) -> list[dict]:
        cfg, _, _ = await self._doc.read()
        jobs = [j for j in cfg.get("jobs", {}).values() if _valid(j)]
        return sorted(copy.deepcopy(jobs), key=lambda j: j.get("position", 0))

    async def get(self, uid: str) -> Optional[dict]:
        cfg, _, _ = await self._doc.read()
        j = cfg.get("jobs", {}).get(uid)
        return copy.deepcopy(j) if _valid(j) else None

    async def due_uids(self, now: datetime) -> list[str]:
        return [j["uid"] for j in await self.list_jobs() if is_due(j, now)]

    # ── setup ────────────────────────────────────────────────────────────────
    async def add(self, uid: str, region: str, target: int, assigned_to: Optional[int],
                  added_by: str, added_by_id: int, now: datetime) -> AddResult:
        """Create the job, or update it if this UID already exists (position,
        history and today's run state are kept)."""
        async with self._lock:
            cfg, corrupt, raw = await self._doc.read()
            jobs = cfg.setdefault("jobs", {})
            existing = jobs.get(uid)
            stamp = now.astimezone(IST).isoformat(timespec="seconds")
            if _valid(existing):
                existing.update(region=region, target=target, updated_at=stamp)
                if assigned_to is not None:
                    existing["assigned_to"] = assigned_to
                job, created = existing, False
            else:
                used = [j.get("position", 0) for j in jobs.values() if isinstance(j, dict)]
                position = max([cfg.get("next_position", 1) - 1, *used, 0]) + 1
                cfg["next_position"] = position + 1
                hhmm = config.AUTOLIKE_TIME
                # added after today's slot -> the first delivery is tomorrow's
                first = now.astimezone(IST).date() + (timedelta(days=1) if now >= slot_for(now, hhmm) else timedelta())
                job = jobs[uid] = {
                    "uid": uid, "region": region, "target": target, "assigned_to": assigned_to,
                    "added_by": added_by, "added_by_id": added_by_id, "position": position,
                    "time": hhmm, "start_date": first.isoformat(), "created_at": stamp, "updated_at": stamp,
                    "last_run_date": None, "last_status": None, "last_given": None, "last_before": None,
                    "last_after": None, "last_run_at": None, "attempt_date": None, "attempts_today": 0,
                    "next_attempt_at": None, "notified": None, "notify_error": None, "history": [],
                }
                created = True
            await self._doc.write(cfg, corrupt, raw)
            return AddResult(copy.deepcopy(job), created)

    # ── daily run ────────────────────────────────────────────────────────────
    async def begin_attempt(self, uid: str, now: datetime) -> Optional[dict]:
        """Atomically claim one attempt. None if the job is not (or no longer) due."""
        async with self._lock:
            cfg, corrupt, raw = await self._doc.read()
            job = cfg.get("jobs", {}).get(uid)
            if not _valid(job) or not is_due(job, now):
                return None
            today = _today(now)
            if job.get("attempt_date") != today:
                job["attempt_date"], job["attempts_today"] = today, 0
            job["attempts_today"] = int(job.get("attempts_today") or 0) + 1
            job["next_attempt_at"] = now.timestamp() + LEASE_SECONDS         # lease
            job["last_status"] = "running"
            await self._doc.write(cfg, corrupt, raw)
            return copy.deepcopy(job)

    async def release_attempt(self, uid: str, now: datetime, status: str, delay: int = 600) -> None:
        """Give the attempt back (e.g. no default API yet): not counted, retried later."""
        async with self._lock:
            cfg, corrupt, raw = await self._doc.read()
            job = cfg.get("jobs", {}).get(uid)
            if not _valid(job):
                return
            job["attempts_today"] = max(0, int(job.get("attempts_today") or 1) - 1)
            job["next_attempt_at"] = now.timestamp() + delay
            job["last_status"] = status
            await self._doc.write(cfg, corrupt, raw)

    async def finish_attempt(self, uid: str, now: datetime, outcome: str, *, given: Optional[int] = None,
                             before: Optional[int] = None, after: Optional[int] = None,
                             kind: Optional[str] = None) -> Optional[dict]:
        """Record the result. Returns {"job", "terminal", "retry_at"}."""
        async with self._lock:
            cfg, corrupt, raw = await self._doc.read()
            job = cfg.get("jobs", {}).get(uid)
            if not _valid(job):
                return None
            today, stamp = _today(now), now.astimezone(IST).isoformat(timespec="seconds")
            n = int(job.get("attempts_today") or 1)
            job.setdefault("history", []).append({
                "at": stamp, "date": today, "attempt": n, "status": outcome, "kind": kind,
                "given": given, "before": before, "after": after})
            del job["history"][:-HISTORY_LIMIT]
            job["last_run_at"] = stamp
            retry_at = None
            if outcome in DONE:
                terminal = True
                job.update(last_run_date=today, last_status=outcome, last_given=given,
                           last_before=before, last_after=after, next_attempt_at=None)
            elif n >= max_attempts():
                terminal = True
                job.update(last_run_date=today, last_status="error", next_attempt_at=None)
            else:
                terminal = False
                retry_at = now.timestamp() + config.AUTOLIKE_RETRY_DELAYS[n - 1]
                job.update(last_status="retrying", next_attempt_at=retry_at)
            await self._doc.write(cfg, corrupt, raw)
            return {"job": copy.deepcopy(job), "terminal": terminal, "retry_at": retry_at}

    async def set_notify_result(self, uid: str, notified: bool, error: Optional[str]) -> None:
        async with self._lock:
            cfg, corrupt, raw = await self._doc.read()
            job = cfg.get("jobs", {}).get(uid)
            if _valid(job):
                job["notified"], job["notify_error"] = notified, error
                await self._doc.write(cfg, corrupt, raw)


store = AutolikeStore()
