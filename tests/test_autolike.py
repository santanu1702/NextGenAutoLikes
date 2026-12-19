import asyncio
import importlib
import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

import config
import strings
from core import like_api
from core.api_store import store as api_store
from core.autolike_store import AutolikeStore, KEY, is_due, store as job_store
from core.scheduler import Scheduler, delivery_status
from database import db
from modules import ALL_MODULES
from tests.helpers import Screen, msg, start_mock
from utils.commands import command_any
from utils.timeutils import IST, pretty_time

OWNER, ADMIN, USER, ASSIGNED = 999, 555, 7, 123456789
EN = strings.get_string("en")
UID1, UID2 = "14160011100", "14160011110"
SECRET_CHECK = "SANTANU"


def ist(h, m=0, s=0, day=0):
    return datetime(2026, 12, 20 + day, h, m, s, tzinfo=IST)


def raw(fn): return getattr(fn, "__wrapped__", fn)


class Notes:
    """Fake notify_user that records messages and can be told to fail."""
    def __init__(self): self.sent, self.fail = [], {}
    async def __call__(self, client, user_id, body, kb=""):
        if user_id in self.fail:
            return False, self.fail[user_id]
        self.sent.append((user_id, body)); return True, None


@pytest.fixture
async def env(tmp_path, monkeypatch):
    db.path = str(tmp_path / "a.db"); await db.connect(); db._lang_cache.clear()
    runner, port, seen = await start_mock()
    await like_api.close()
    monkeypatch.setattr(like_api, "HTTP_TIMEOUT", 0.6)
    monkeypatch.setattr(config, "AUTOLIKE_JOB_GAP", 0)
    mods = {m: importlib.import_module(f"modules.{m}") for m in ALL_MODULES}
    scr, notes = Screen(), Notes()
    import utils.decorators as deco
    for m in [*mods.values(), deco]:
        for n, f in (("send_screen", scr.send), ("edit_screen", scr.edit), ("answer", scr.answer)):
            if hasattr(m, n): setattr(m, n, f)
    monkeypatch.setattr(mods["autolike"], "notify_user", notes)
    monkeypatch.setattr(mods["autolike"], "now_ist", lambda: ist(3, 0))
    base = f"http://127.0.0.1:{port}/like"
    await api_store.add("1", f"{base}?uid={{uid}}&region={{region}}&key={SECRET_CHECK}")
    sched = Scheduler(client=object(), notify=notes)
    yield mods, scr, notes, seen, sched, base
    await sched.stop(); await like_api.close(); await runner.cleanup(); await db.close()


async def autolike(mods, user, text, first_name="Santanu"):
    m = msg(user, text); m.from_user.first_name = first_name
    flt = command_any("autolike")
    assert await flt(None, m) is True
    await raw(mods["autolike"].autolike_cmd)(None, m)
    return m


async def add_job(uid=UID1, region="IND", target=100, assigned=None, now=None):
    return (await job_store.add(uid, region, target, assigned, "Owner", OWNER, now or ist(3, 0))).job


# ═════════════════════════ /autolike command ═════════════════════════════════
async def test_autolike_with_and_without_slash_and_with_or_without_user_id(env):
    mods, scr, notes, *_ = env
    await autolike(mods, OWNER, "/autolike ind 1234567890 100 123456789")
    await autolike(mods, OWNER, "autolike bd 2234567890 50")
    one, two = scr.sent[0][0], scr.sent[1][0]
    assert EN["al_added_title"] in one and EN["al_footer"] in one
    for label, value in (("lf_uid", "1234567890"), ("lf_region", "IND"), ("al_target", "100"), ("al_position", "1"),
                         ("al_time", "04:00 AM IST"), ("al_added_by", "Santanu")):
        assert f"{EN[label]}: <b>{value}</b>" in one, label
    assert f"{EN['al_assigned']}: <b><code>123456789</code></b>" in one
    assert f"{EN['lf_region']}: <b>BD</b>" in two and f"{EN['al_position']}: <b>2</b>" in two
    assert f"{EN['al_assigned']}: <b>{EN['val_none']}</b>" in two                      # works without a user id
    assert EN["al_notified_ok"] in one and EN["al_notified_ok"] not in two
    assert [u for u, _ in notes.sent] == [ASSIGNED]                                       # only the assigned user was told
    jobs = {j["uid"]: j for j in await job_store.list_jobs()}
    j = jobs["1234567890"]
    assert (j["region"], j["target"], j["assigned_to"], j["position"], j["time"], j["added_by"], j["added_by_id"]) == \
           ("IND", 100, ASSIGNED, 1, "04:00", "Santanu", OWNER)
    assert jobs["2234567890"]["assigned_to"] is None and jobs["2234567890"]["position"] == 2
    assert j["start_date"] == "2026-12-20"                                                # added before 04:00 -> runs today


async def test_assigned_user_gets_the_setup_notification_in_their_language(env):
    mods, scr, notes, *_ = env
    await db.set_lang(ASSIGNED, "hi")
    await autolike(mods, OWNER, "/autolike ind 1234567890 100 123456789")
    uid, body = notes.sent[0]
    hi = strings.get_string("hi")
    assert uid == ASSIGNED and hi["al_noti_added_title"] in body
    assert "<b>1234567890</b>" in body and "<b>IND</b>" in body and "<b>100</b>" in body and "04:00 AM IST" in body


async def test_autolike_survives_restart_and_positions_keep_counting(env):
    mods, scr, notes, *_ = env
    await autolike(mods, OWNER, "/autolike ind 1234567890 100 123456789")
    await autolike(mods, OWNER, "/autolike sg 3234567890 10")
    await db.close(); db._lang_cache.clear(); await db.connect()                          # restart
    jobs = await job_store.list_jobs()
    assert [(j["uid"], j["position"], j["assigned_to"]) for j in jobs] == [("1234567890", 1, ASSIGNED), ("3234567890", 2, None)]
    await autolike(mods, OWNER, "/autolike us 4234567890 5")
    assert scr.sent[-1][0].count(f"{EN['al_position']}: <b>3</b>") == 1
    assert json.loads(await db.get_setting(KEY))["next_position"] == 4


async def test_input_validation_saves_nothing(env):
    mods, scr, notes, *_ = env
    for text in ("/autolike", "/autolike ind 1234567890", "/autolike ind 1234567890 100 123456789 extra",
                 "/autolike xx 1234567890 100", "/autolike ind 12ab 100", "/autolike ind 123 100",
                 "/autolike ind 1234567890 0", "/autolike ind 1234567890 abc", "/autolike ind 1234567890 100001", "/autolike ind 1234567890 -5"):
        await autolike(mods, OWNER, text)
    assert await job_store.list_jobs() == [] and notes.sent == []
    assert len(scr.sent) == 10 and EN["al_usage_title"] in scr.sent[0][0]
    assert "XX" in scr.sent[3][0] and EN["al_bad_target"].split("{0}")[0] in scr.sent[6][0]


async def test_invalid_user_id_still_saves_the_autolike_with_a_clear_warning(env):
    mods, scr, notes, *_ = env
    await autolike(mods, OWNER, "/autolike ind 1234567890 100 abc")
    out = scr.sent[-1][0]
    assert EN["al_added_title"] in out and "<code>abc</code>" in out and EN["al_invalid_user"].split("{0}")[0] in out
    job = (await job_store.list_jobs())[0]
    assert job["assigned_to"] is None and notes.sent == []


@pytest.mark.parametrize("reason", ["not_started", "blocked", "deactivated", "other"])
async def test_unreachable_user_is_reported_and_autolike_is_kept(env, reason):
    mods, scr, notes, *_ = env
    notes.fail[ASSIGNED] = reason
    await autolike(mods, OWNER, "/autolike ind 1234567890 100 123456789")
    out = scr.sent[-1][0]
    assert EN["al_added_title"] in out and EN["al_notified_ok"] not in out
    assert EN["al_reasons"][reason] in out and EN["al_notify_failed"].split("{0}")[0] in out
    job = (await job_store.list_jobs())[0]
    assert job["assigned_to"] == ASSIGNED and job["notified"] is False and job["notify_error"] == reason


async def test_same_uid_updates_in_place_and_keeps_position(env):
    mods, scr, notes, *_ = env
    await autolike(mods, OWNER, "/autolike ind 1234567890 100 123456789")
    await autolike(mods, OWNER, "/autolike ind 9234567890 7")
    await autolike(mods, OWNER, "/autolike bd 1234567890 250")                            # same uid, new region/target, no user id
    out = scr.sent[-1][0]
    assert EN["al_updated_title"] in out and f"{EN['al_position']}: <b>1</b>" in out and f"{EN['al_target']}: <b>250</b>" in out
    j = await job_store.get("1234567890")
    assert (j["region"], j["target"], j["assigned_to"]) == ("BD", 250, ASSIGNED)           # assignment kept
    assert len(await job_store.list_jobs()) == 2


@pytest.mark.parametrize("user", [ADMIN, USER])
async def test_autolike_is_owner_only(env, user):
    mods, scr, notes, *_ = env
    await autolike(mods, user, "/autolike ind 1234567890 100 123456789")
    await autolike(mods, user, "autolike ind 1234567890 100")
    assert await job_store.list_jobs() == [] and notes.sent == []
    assert all(EN["err_owner_only"] in b for b, _ in scr.sent) and len(scr.sent) == 2


async def test_autolike_added_after_the_daily_time_starts_tomorrow(env, monkeypatch):
    mods, scr, notes, *_ = env
    monkeypatch.setattr(mods["autolike"], "now_ist", lambda: ist(10, 0))
    await autolike(mods, OWNER, "/autolike ind 1234567890 100")
    assert (await job_store.list_jobs())[0]["start_date"] == "2026-12-21"


# ═════════════════════════ timing helpers ════════════════════════════════════
def test_default_time_is_4am_ist_which_is_2230_utc():
    assert config.AUTOLIKE_TIME == "04:00" and pretty_time("04:00") == "04:00 AM IST" and pretty_time("16:30") == "04:30 PM IST"
    job = {"uid": "1", "region": "IND", "time": "04:00", "start_date": "2026-12-20"}
    utc = timezone.utc
    assert not is_due(job, datetime(2026, 12, 19, 22, 29, 59, tzinfo=utc))                # 03:59:59 IST on the 20th
    assert is_due(job, datetime(2026, 12, 19, 22, 30, 0, tzinfo=utc))                      # 04:00:00 IST on the 20th
    assert not is_due({**job, "last_run_date": "2026-12-20"}, ist(9))


# ═════════════════════════ daily scheduler ═══════════════════════════════════
async def test_runs_at_4am_ist_once_per_day_and_again_next_day(env):
    mods, scr, notes, seen, sched, base = env
    await add_job(assigned=ASSIGNED)
    assert await sched.run_due(ist(3, 59, 59)) == [] and seen == []                        # before the time
    assert await sched.run_due(ist(4, 0, 0)) == [UID1] and len(seen) == 1                  # at 04:00 IST
    assert seen[0]["q"]["uid"] == UID1 and seen[0]["q"]["region"] == "IND"
    for t in (ist(4, 0, 5), ist(4, 1), ist(12), ist(23, 59)):                              # never twice the same day
        assert await sched.run_due(t) == []
    assert len(seen) == 1
    assert await sched.run_due(ist(4, 0, 0, day=1)) == [UID1] and len(seen) == 2          # next day
    j = await job_store.get(UID1)
    assert j["last_run_date"] == "2026-12-21" and j["last_status"] == "success" and j["last_given"] == 100
    assert [h["date"] for h in j["history"]] == ["2026-12-20", "2026-12-21"]               # history stored


async def test_concurrent_passes_never_double_run(env):
    mods, scr, notes, seen, sched, base = env
    await add_job(assigned=ASSIGNED)
    other = Scheduler(object(), notify=notes)                                              # even a second scheduler instance
    results = await asyncio.gather(*[sched.run_due(ist(5)) for _ in range(3)], other.run_due(ist(5)))
    assert len(seen) == 1 and sum(len(r) for r in results) == 1 and len(notes.sent) == 1


async def test_delivery_notification_contents_and_language(env):
    mods, scr, notes, seen, sched, base = env
    await db.set_lang(ASSIGNED, "hinglish")
    await add_job(assigned=ASSIGNED)
    await sched.run_due(ist(4, 0, 1))
    uid, body = notes.sent[0]
    hl = strings.get_string("hinglish")
    assert uid == ASSIGNED and hl["al_noti_done_title"] in body
    for label, value in (("lf_uid", UID1), ("lf_region", "IND"), ("al_target", "100"), ("lf_before", "8533"), ("lf_given", "100"), ("lf_current", "8633")):
        assert f"{hl[label]}: <b>{value}</b>" in body, label
    assert hl["al_st_success"] in body
    j = await job_store.get(UID1)
    assert j["notified"] is True and j["notify_error"] is None


async def test_job_without_assigned_user_runs_normally(env):
    mods, scr, notes, seen, sched, base = env
    await add_job(assigned=None)
    await sched.run_due(ist(4, 0, 1))
    assert len(seen) == 1 and notes.sent == [] and (await job_store.get(UID1))["last_status"] == "success"


async def test_notification_failure_never_undoes_the_delivery(env, caplog):
    mods, scr, notes, seen, sched, base = env
    notes.fail[ASSIGNED] = "blocked"
    await add_job(assigned=ASSIGNED); await add_job(uid=UID2, assigned=None)
    caplog.set_level("WARNING")
    assert await sched.run_due(ist(4, 0, 1)) == [UID1, UID2]
    j = await job_store.get(UID1)
    assert j["last_status"] == "success" and j["last_run_date"] == "2026-12-20" and j["notified"] is False and j["notify_error"] == "blocked"
    assert await sched.run_due(ist(6)) == []                                                # and it is not re-run to "fix" that


async def test_notification_that_raises_is_contained(env):
    mods, scr, notes, seen, sched, base = env
    async def boom(*a, **k): raise RuntimeError("telegram exploded")
    s2 = Scheduler(object(), notify=boom)
    await add_job(assigned=ASSIGNED)
    assert await s2.run_due(ist(4, 0, 1)) == [UID1]
    assert (await job_store.get(UID1))["last_status"] == "success"


@pytest.mark.parametrize("uid,target,status,notified", [
    (UID1, 100, "success", True), (UID1, 80, "success", True),          # 100 given >= target
    ("14160011107", 100, "partial", True),                              # 50 of 100
    ("14160011101", 100, "failed", False),                              # API says 0 likes: not success, not retried, no message
])
async def test_delivery_status_and_zero_handling(env, uid, target, status, notified):
    mods, scr, notes, seen, sched, base = env
    await add_job(uid=uid, target=target, assigned=ASSIGNED)
    await sched.run_due(ist(4, 0, 1))
    j = await job_store.get(uid)
    assert j["last_status"] == status and j["last_run_date"] == "2026-12-20" and len(notes.sent) == int(notified)
    assert await sched.run_due(ist(4, 30)) == [] and len(seen) == 1                         # final for the day
    if status == "partial":
        assert strings.get_string("en")["al_st_partial"] in notes.sent[0][1]
    assert delivery_status(0, 5) == "failed" and delivery_status(5, 5) == "success" and delivery_status(4, 5) == "partial"


async def test_api_errors_retry_with_backoff_then_give_up_for_the_day(env, caplog):
    mods, scr, notes, seen, sched, base = env
    caplog.set_level("DEBUG")
    await add_job(uid="14160011102", assigned=ASSIGNED)                                      # provider answers HTTP 500
    delays = config.AUTOLIKE_RETRY_DELAYS
    t = ist(4, 0, 0)
    assert await sched.run_due(t) == ["14160011102"] and len(seen) == 1
    j = await job_store.get("14160011102")
    assert j["last_status"] == "retrying" and j["last_run_date"] is None and j["attempts_today"] == 1
    assert await sched.run_due(t + timedelta(seconds=delays[0] - 1)) == []                   # too early
    for n, d in enumerate(delays, start=2):
        t = t + timedelta(seconds=d + 1)
        assert await sched.run_due(t) == ["14160011102"], n
        assert len(seen) == n
    j = await job_store.get("14160011102")
    assert j["last_status"] == "error" and j["last_run_date"] == "2026-12-20" and j["attempts_today"] == 1 + len(delays)
    assert await sched.run_due(t + timedelta(hours=3)) == [] and len(seen) == 1 + len(delays)   # gave up for today
    assert notes.sent == []                                                                  # nothing "delivered"
    assert [h["status"] for h in j["history"]] == ["error"] * (1 + len(delays))
    assert await sched.run_due(ist(4, 0, 0, day=1)) == ["14160011102"]                       # tomorrow it tries afresh
    assert (await job_store.get("14160011102"))["attempts_today"] == 1
    ours = " ".join(r.getMessage() for r in caplog.records if not r.name.startswith("aiohttp.access"))
    assert SECRET_CHECK not in ours and "127.0.0.1" not in ours


async def test_retry_succeeds_after_a_temporary_api_failure(env):
    mods, scr, notes, seen, sched, base = env
    await add_job(uid="14160011108", assigned=ASSIGNED)                                      # 503 once, then fine
    await sched.run_due(ist(4, 0, 0))
    assert (await job_store.get("14160011108"))["last_status"] == "retrying" and notes.sent == []
    await sched.run_due(ist(4, 5, 1))
    j = await job_store.get("14160011108")
    assert j["last_status"] == "success" and j["attempts_today"] == 2 and len(notes.sent) == 1
    assert await sched.run_due(ist(9)) == []


async def test_no_default_api_waits_without_burning_attempts_then_runs(env):
    mods, scr, notes, seen, sched, base = env
    await db.set_setting("autolike_config", "{}")                                             # no APIs at all
    await add_job(assigned=ASSIGNED)
    assert await sched.run_due(ist(4, 0, 1)) == [] and seen == []
    j = await job_store.get(UID1)
    assert j["attempts_today"] == 0 and j["last_status"] == "no_api" and j["last_run_date"] is None
    await api_store.add("1", f"{base}?uid={{uid}}&region={{region}}")                         # owner adds an API later that day
    assert await sched.run_due(ist(4, 5)) == []                                               # still inside the short wait
    assert await sched.run_due(ist(4, 12)) == [UID1] and (await job_store.get(UID1))["last_status"] == "success"


async def test_job_added_after_the_time_waits_for_tomorrow(env):
    mods, scr, notes, seen, sched, base = env
    await add_job(now=ist(10, 0))
    assert await sched.run_due(ist(10, 5)) == [] and await sched.run_due(ist(23, 59)) == []
    assert await sched.run_due(ist(4, 0, 0, day=1)) == [UID1]


async def test_restart_continues_without_duplicates_and_catches_up(env):
    mods, scr, notes, seen, sched, base = env
    await add_job(assigned=ASSIGNED); await add_job(uid=UID2)
    await sched.run_due(ist(4, 0, 1))                                                          # both done
    assert len(seen) == 2
    await db.close(); db._lang_cache.clear(); await db.connect()                              # restart
    fresh = Scheduler(object(), notify=notes)
    assert await fresh.run_due(ist(4, 5)) == [] and await fresh.run_due(ist(18)) == [] and len(seen) == 2
    assert await fresh.run_due(ist(4, 0, 0, day=1)) == [UID1, UID2]                           # keeps going the next day
    # bot was down at 04:00 and comes back at 09:30: same-day catch-up, exactly once
    await db.set_setting(KEY, json.dumps({"jobs": {}, "next_position": 1}))
    await add_job(uid=UID1, now=ist(3, 0, 0, day=2))
    assert await fresh.run_due(ist(9, 30, 0, day=2)) == [UID1] and await fresh.run_due(ist(9, 31, 0, day=2)) == []


async def test_crash_in_the_middle_of_a_call_does_not_cause_a_duplicate_immediately(env):
    mods, scr, notes, seen, sched, base = env
    await add_job()
    claimed = await job_store.begin_attempt(UID1, ist(4, 0, 0))                                # process died after claiming
    assert claimed and claimed["attempts_today"] == 1
    assert await sched.run_due(ist(4, 0, 30)) == [] and seen == []                             # lease still active
    assert await sched.run_due(ist(4, 11, 0)) == [UID1] and len(seen) == 1                     # lease expired -> retried once
    assert (await job_store.get(UID1))["attempts_today"] == 2


async def test_one_crashing_job_does_not_stop_the_others_or_the_loop(env, monkeypatch):
    mods, scr, notes, seen, sched, base = env
    await add_job(uid=UID1); await add_job(uid=UID2)
    real = like_api.send_like
    async def flaky(url, uid, region):
        if uid == UID1: raise RuntimeError("unexpected bug")
        return await real(url, uid, region)
    monkeypatch.setattr(like_api, "send_like", flaky)
    assert await sched.run_due(ist(4, 0, 1)) == [UID2]                                         # UID1 crashed, UID2 still ran
    assert (await job_store.get(UID2))["last_status"] == "success"


async def test_slow_api_does_not_block_the_event_loop(env):
    mods, scr, notes, seen, sched, base = env
    await add_job(uid="14160011109")                                                            # API takes 0.3 s
    ticks = 0
    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01); ticks += 1
    t = asyncio.create_task(ticker())
    await sched.run_due(ist(4, 0, 1))
    t.cancel()
    assert (await job_store.get("14160011109"))["last_status"] == "success"
    assert ticks >= 15                                                                          # the loop kept running meanwhile


async def test_background_loop_runs_jobs_by_itself_and_stops_cleanly(env, monkeypatch):
    mods, scr, notes, seen, sched, base = env
    import core.scheduler as sm
    monkeypatch.setattr(config, "AUTOLIKE_POLL_SECONDS", 0.05)
    monkeypatch.setattr(sm, "now_ist", lambda: ist(4, 30))
    await add_job(assigned=ASSIGNED)
    await sched.start(); await sched.start()                                                    # second start is a no-op
    for _ in range(60):
        await asyncio.sleep(0.05)
        if (await job_store.get(UID1))["last_status"] == "success": break
    assert (await job_store.get(UID1))["last_status"] == "success" and len(seen) == 1 and len(notes.sent) == 1
    await sched.stop()
    assert sched._task is None
    await sched.stop()                                                                          # idempotent


async def test_corrupt_job_document_is_backed_up_not_lost_or_crashing(env):
    mods, scr, notes, seen, sched, base = env
    await db.set_setting(KEY, "{broken")
    assert await job_store.list_jobs() == [] and await sched.run_due(ist(5)) == []
    await add_job()
    rows = await db._run("SELECT key, value FROM settings", fetch="all")
    assert [r["value"] for r in rows if r["key"].startswith(KEY + ".corrupt.")] == ["{broken"]
    assert len(await job_store.list_jobs()) == 1
