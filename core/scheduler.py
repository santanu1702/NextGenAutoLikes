"""
core/scheduler.py — runs every configured autolike once a day at its IST time.

* One asyncio task; every API request is awaited (aiohttp), so the bot's event loop
  is never blocked, and a slow UID never delays Telegram updates.
* All state lives in the database (core/autolike_store.py), so a restart simply
  picks up where it left off: same-day catch-up if the bot was down at 04:00, and
  no second run for a UID that already finished today.
* One API call per UID per day. API errors are retried after 5 / 15 / 30 minutes
  (AUTOLIKE_RETRY_DELAYS); a "0 likes given" reply is final for the day (the API's
  own daily limit), it is not hammered.
* Delivery notifications go to the assigned user only for success / partial; a
  failing notification is recorded and never undoes the delivery.
"""
import asyncio
import logging
from datetime import datetime
from typing import Optional

import config
from core import like_api
from core.api_store import store as api_store
from core.autolike_store import store as job_store
from database import db
from strings import get_string
from utils import screens
from utils.helpers import notify_user
from utils.timeutils import now_ist

log = logging.getLogger("FFLike.scheduler")


def delivery_status(given: int, target: int) -> str:
    """success: target reached · partial: some likes · failed: none (API limit reached)."""
    if given <= 0:
        return "failed"
    return "success" if given >= target else "partial"


class Scheduler:
    def __init__(self, client, notify=notify_user):
        self._client = client
        self._notify = notify
        self._task: Optional[asyncio.Task] = None
        self._run_lock = asyncio.Lock()
        self._last_no_api_log = 0.0

    # ── lifecycle ────────────────────────────────────────────────────────────
    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="autolike-scheduler")
            log.info("Autolike scheduler started (daily at %s IST)", config.AUTOLIKE_TIME)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
            log.info("Autolike scheduler stopped")

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("scheduler pass failed (will try again)")
            await asyncio.sleep(config.AUTOLIKE_POLL_SECONDS)

    # ── one pass ─────────────────────────────────────────────────────────────
    async def run_due(self, now: Optional[datetime] = None) -> list[str]:
        """Run every job that is due. Returns the UIDs that were attempted."""
        attempted = []
        async with self._run_lock:                       # a pass never overlaps another
            clock = (lambda: now) if now is not None else now_ist
            for uid in await job_store.due_uids(clock()):
                try:
                    if await self.run_job(uid, clock()):
                        attempted.append(uid)
                        await asyncio.sleep(config.AUTOLIKE_JOB_GAP)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("autolike job %s crashed (other jobs continue)", uid)
        return attempted

    async def run_job(self, uid: str, now: datetime) -> bool:
        job = await job_store.begin_attempt(uid, now)
        if job is None:
            return False                                  # already done today / not due / lease active
        entry = await api_store.get_default()
        if entry is None:
            await job_store.release_attempt(uid, now, "no_api")
            if now.timestamp() - self._last_no_api_log > 3600:
                self._last_no_api_log = now.timestamp()
                log.warning("autolike waiting: no default API configured (/addautolikeapi)")
            return False
        try:
            result = await like_api.send_like(entry.url, uid, job["region"])
        except like_api.LikeApiError as e:
            log.warning("autolike %s attempt %s failed: %s (%s)", uid, job["attempts_today"], e.kind, e.detail)
            fin = await job_store.finish_attempt(uid, now, "error", kind=e.kind)
            if fin and not fin["terminal"]:
                log.info("autolike %s will retry in %ss", uid, int(fin["retry_at"] - now.timestamp()))
            return True
        status = delivery_status(result.likes_added, job["target"])
        await job_store.finish_attempt(uid, now, status, given=result.likes_added,
                                       before=result.likes_before, after=result.likes_after)
        log.info("autolike %s region=%s: %s (given=%s target=%s)", uid, job["region"], status,
                 result.likes_added, job["target"])
        if status in ("success", "partial") and job.get("assigned_to"):
            await self._notify_delivery(job, result, status)
        return True

    async def _notify_delivery(self, job: dict, result, status: str) -> None:
        user_id = job["assigned_to"]
        try:
            lang = get_string(await db.get_lang(user_id))
            ok, reason = await self._notify(self._client, user_id, screens.autolike_notify_delivered(lang, job, result, status))
        except Exception as e:
            ok, reason = False, type(e).__name__
        await job_store.set_notify_result(job["uid"], ok, None if ok else reason)
        if not ok:
            log.warning("autolike %s delivered, but user %s could not be notified: %s", job["uid"], user_id, reason)
