"""Command-level tests (fake Telegram layer, real DB, mock Autolike provider)."""
import importlib
import json
import sqlite3

import pytest

import config
import strings
from core import like_api
from core.api_store import KEY, ApiStore, store
from database import Database, db
from tests.helpers import SECRET, Screen, msg, start_mock
from utils.commands import command_any
from modules import ALL_MODULES

OWNER, ADMIN, USER = 999, 555, 7
LANG = strings.get_string("en")
FLT = {n: command_any(n) for n in ("likeff", "addautolikeapi", "autolikeapilist")}


def has(out: str, template: str) -> bool:
    """True if every literal piece of a message template (split at {0}, {1}…) appears in out."""
    import re as _re
    return all(part in out for part in _re.split(r"\{\d*\}", template) if part.strip())


def raw(fn):
    return getattr(fn, "__wrapped__", fn)


@pytest.fixture
async def env(tmp_path):
    db.path = str(tmp_path / "t.db"); await db.connect(); db._lang_cache.clear()
    runner, port, seen = await start_mock()
    await like_api.close()
    old_t = like_api.HTTP_TIMEOUT; like_api.HTTP_TIMEOUT = 0.6
    mods = {m: importlib.import_module(f"modules.{m}") for m in ALL_MODULES}
    scr = Screen()
    import utils.decorators as deco
    for m in [*mods.values(), deco]:
        for n, f in (("send_screen", scr.send), ("edit_screen", scr.edit), ("answer", scr.answer)):
            if hasattr(m, n): setattr(m, n, f)
    mods["admin"]._in_flight.clear(); mods["admin"]._pending.clear()
    # tests talk to 127.0.0.1, which the production validator forbids -> allow private hosts here only
    mods["admin"].validate_api_url = lambda u: like_api.validate_api_url(u, allow_private=True)
    base = f"http://127.0.0.1:{port}/like"
    yield mods, scr, seen, base
    like_api.HTTP_TIMEOUT = old_t
    await like_api.close(); await runner.cleanup(); await db.close()


async def run(mods, user, text, which):
    """Run the real filter (slash or no slash) then the real handler."""
    m = msg(user, text)
    assert await FLT[which](None, m) is True, f"filter rejected {text!r}"
    handler = {"likeff": "admin", "addautolikeapi": "admin", "autolikeapilist": "owner"}[which]
    fn = {"likeff": "likeff_cmd", "addautolikeapi": "addapi_cmd", "autolikeapilist": "apilist_cmd"}[which]
    await raw(getattr(mods[handler], fn))(None, m)
    return m


def cb(data, uid):
    import types
    return types.SimpleNamespace(data=data, from_user=types.SimpleNamespace(id=uid, first_name="x", username=""),
                                 message=types.SimpleNamespace(id=1, chat=types.SimpleNamespace(id=uid)))


async def add_api(env, num, tpl):
    mods, scr, seen, base = env
    await run(mods, ADMIN, f"/addautolikeapi {num} {base}{tpl}", "addautolikeapi")


# ── 1-4: /likeff ─────────────────────────────────────────────────────────────
async def test_likeff_slash_and_noslash_work_identically_success(env):
    mods, scr, seen, base = env
    await add_api(env, 1, "?uid={uid}&region={region}")
    m1 = await run(mods, ADMIN, "/likeff ind 14160011100", "likeff")
    m2 = await run(mods, OWNER, "likeff ind 14160011100", "likeff")
    assert m1.command == m2.command == ["likeff", "ind", "14160011100"]
    first, second = scr.edited[0][0], scr.edited[1][0]
    assert first == second                                  # identical output
    for expect in (LANG["lf_ok_title"], f"{LANG['lf_name']}: <b>ZEXXY⁰³³⁶²</b>", f"{LANG['lf_uid']}: <b>14160011100</b>",
                   f"{LANG['lf_level']}: <b>3</b>", f"{LANG['lf_region']}: <b>IND</b>", f"{LANG['lf_before']}: <b>8533</b>",
                   f"{LANG['lf_given']}: <b>100</b>", f"{LANG['lf_current']}: <b>8633</b>", f"{LANG['lf_status']}: <b>{LANG['lf_st_ok']}</b>"):
        assert expect in first, expect
    assert [s["q"]["region"] for s in seen] == ["IND", "IND"] and seen[0]["q"]["uid"] == "14160011100"


async def test_zero_likes_is_failed_never_success(env):
    mods, scr, seen, base = env
    await add_api(env, 1, "?uid={uid}&server_name={server}")
    await run(mods, ADMIN, "likeff ind 14160011101", "likeff")
    out = scr.edited[-1][0]
    assert LANG["lf_fail_title"] in out and LANG["lf_ok_title"] not in out
    assert f"{LANG['lf_given']}: <b>0</b>" in out and f"{LANG['lf_current']}: <b>8633</b>" in out
    assert f"{LANG['lf_status']}: <b>{LANG['lf_st_fail']}</b>" in out and LANG["lf_st_ok"] not in out.replace(LANG["lf_ok_title"], "")
    assert await db.successes_today(ADMIN) == 0
    rows = await db._run("SELECT status FROM requests", fetch="all")
    assert [r["status"] for r in rows] == ["failed"]


async def test_dynamic_player_name_is_escaped(env):
    mods, scr, seen, base = env
    await add_api(env, 1, "?uid={uid}&region={region}")
    await run(mods, OWNER, "/likeff IND 14160011106", "likeff")
    assert "&lt;b&gt;&amp;Evil&lt;/b&gt;" in scr.edited[-1][0] and "<b>&Evil" not in scr.edited[-1][0]


@pytest.mark.parametrize("uid,key", [("14160011102", "like_api_error"), ("14160011103", "like_bad_response"),
                                      ("14160011104", "like_bad_response"), ("14160011105", "like_timeout")])
async def test_api_failures_show_api_error_not_a_like_result(env, uid, key, caplog):
    mods, scr, seen, base = env
    await add_api(env, 1, f"?uid={{uid}}&region={{region}}&key={SECRET}")
    caplog.set_level("DEBUG")
    await run(mods, ADMIN, f"/likeff ind {uid}", "likeff")
    out = scr.edited[-1][0]
    assert has(out, LANG[key])
    assert LANG["lf_ok_title"] not in out and LANG["lf_fail_title"] not in out and LANG["lf_given"] not in out
    assert SECRET not in out and "127.0.0.1" not in out
    ours = " ".join(r.getMessage() for r in caplog.records if not r.name.startswith("aiohttp.access"))
    assert SECRET not in ours and "127.0.0.1" not in ours
    assert await db.successes_today(ADMIN) == 0


# ── 6-8: validation, missing default ─────────────────────────────────────────
async def test_invalid_uid_invalid_region_and_usage(env):
    mods, scr, seen, base = env
    await add_api(env, 1, "?uid={uid}&region={region}")
    scr.sent.clear()
    for text in ("/likeff ind 12ab", "likeff ind 123", "likeff ind 1234567890123"):
        await run(mods, ADMIN, text, "likeff")
    assert all(LANG["err_title"] in b for b, _ in scr.sent[-3:])
    await run(mods, ADMIN, "/likeff zz 14160011100", "likeff")
    assert "ᴢᴢ" not in scr.sent[-1][0] and "ZZ" in scr.sent[-1][0]
    await run(mods, ADMIN, "likeff", "likeff"); await run(mods, ADMIN, "/likeff ind", "likeff")
    assert LANG["likeff_usage_title"] in scr.sent[-1][0]
    assert seen == []                                       # none of these reached the API


async def test_missing_default_api(env):
    mods, scr, seen, base = env
    await run(mods, ADMIN, "/likeff ind 14160011100", "likeff")
    assert has(scr.sent[-1][0], LANG["likeff_no_api"]) and seen == []
    await run(mods, OWNER, "likeff ind 14160011100", "likeff")
    assert seen == []


# ── 9-13: /addautolikeapi ────────────────────────────────────────────────────
async def test_add_region_server_key_and_extra_params_preserved(env):
    mods, scr, seen, base = env
    urls = {
        "1": "https://your-vercel-app.vercel.app/like?uid={uid}&region={region}",
        "2": "https://your-vercel-app.vercel.app/like?uid={uid}&server_name={server}",
        "3": "https://your-vercel-app.vercel.app/like?uid={uid}&server_name={server}&key=SANTANU",
        "4": "https://your-vercel-app.vercel.app/like?uid={uid}&region={region}&key=SANTANU",
        "5": "https://h.io/like?lang=en&uid={uid}&region={region}&server_name={server}&key=a%2Bb&x=1%202&flag",
    }
    mods["admin"].validate_api_url = like_api.validate_api_url          # real validator (public hosts)
    for n, u in urls.items():                                           # mix slash / no-slash
        await run(mods, ADMIN, ("/" if int(n) % 2 else "") + f"addautolikeapi {n} {u}", "addautolikeapi")
    stored = {a.num: a.url for a in await store.list_apis()}
    assert stored == urls                                               # saved byte-for-byte, not split at &
    assert await store.default_num() == "1"                             # first API became default
    out = " ".join(b for b, _ in scr.sent)
    assert "SANTANU" not in out and "vercel" not in out and "a%2Bb" not in out    # admins never see URL/key
    assert strings.get_string("en")["addapi_saved_title"] in scr.sent[0][0]


async def test_invalid_api_input_rejected_and_nothing_stored(env):
    mods, scr, seen, base = env
    mods["admin"].validate_api_url = like_api.validate_api_url
    bad = ["addautolikeapi", "addautolikeapi 1", "addautolikeapi abc https://a.io/l?uid={uid}&region={region}",
           "addautolikeapi 0 https://a.io/l?uid={uid}&region={region}", "addautolikeapi 1000 https://a.io/l?uid={uid}&region={region}",
           "addautolikeapi 1 ftp://a.io/l?uid={uid}&region={region}", "addautolikeapi 1 https://a.io/l?region={region}",
           "addautolikeapi 1 https://a.io/l?uid={uid}", "addautolikeapi 1 https://a.io/l?uid={uid}&region={nope}",
           "addautolikeapi 1 http://localhost/l?uid={uid}&region={region}", "addautolikeapi 1 https://a.io/l?uid={uid}&region={region} extra"]
    for text in bad:
        await run(mods, ADMIN, text, "addautolikeapi")
    assert await store.list_apis() == [] and await store.default_num() is None
    assert len(scr.sent) == len(bad)


async def test_duplicate_number_warns_then_replaces_or_cancels_never_silent(env):
    mods, scr, seen, base = env
    mods["admin"].validate_api_url = like_api.validate_api_url
    u1 = "https://a.io/like?uid={uid}&region={region}"
    u2 = "https://b.io/like?uid={uid}&server_name={server}&key=SANTANU"
    await run(mods, ADMIN, f"addautolikeapi 1 {u1}", "addautolikeapi")
    await run(mods, ADMIN, f"addautolikeapi 1 {u1}", "addautolikeapi")            # same URL
    assert strings.get_string("en")["addapi_unchanged"].split("{0}")[-1][:20] in scr.sent[-1][0]
    await run(mods, ADMIN, f"/addautolikeapi 1 {u2}", "addautolikeapi")           # different URL -> warning
    body, kbd = scr.sent[-1]
    assert LANG["addapi_dup_title"] in body and "ap:y:" in kbd and "ap:n:" in kbd
    assert (await store.list_apis())[0].url == u1                                 # NOT overwritten
    tok = kbd.split('data="ap:n:')[1].split('"')[0]
    # someone else cannot confirm; an expired/unknown token is refused
    await raw(mods["admin"].addapi_confirm_cb)(None, cb(f"ap:y:{tok}", OWNER))
    assert (await store.list_apis())[0].url == u1 and scr.answers[-1][1] is True
    await raw(mods["admin"].addapi_confirm_cb)(None, cb("ap:y:deadbeef", ADMIN)); assert scr.answers[-1][1] is True
    await raw(mods["admin"].addapi_confirm_cb)(None, cb(f"ap:n:{tok}", ADMIN))     # cancel
    assert (await store.list_apis())[0].url == u1 and LANG["addapi_cancelled"] in scr.edited[-1][0]
    await run(mods, ADMIN, f"addautolikeapi 1 {u2}", "addautolikeapi")             # new warning, confirm
    tok2 = scr.sent[-1][1].split('data="ap:y:')[1].split('"')[0]
    await raw(mods["admin"].addapi_confirm_cb)(None, cb(f"ap:y:{tok2}", ADMIN))
    assert (await store.list_apis())[0].url == u2 and LANG["addapi_updated_title"] in scr.edited[-1][0]
    assert await store.default_num() == "1"
    assert "SANTANU" not in scr.edited[-1][0]


# ── default selection ────────────────────────────────────────────────────────
async def test_only_the_default_api_is_called_and_default_is_switchable(env):
    mods, scr, seen, base = env
    await add_api(env, 1, "?uid={uid}&region={region}")
    await add_api(env, 2, "?uid={uid}&server_name={server}&key=" + SECRET)
    assert await store.default_num() == "1"
    await run(mods, OWNER, "likeff ind 14160011100", "likeff")
    assert len(seen) == 1 and seen[0]["raw"] == "uid=14160011100&region=IND"      # API 1 only
    await raw(mods["owner"].set_default_cb)(None, cb("ad:2", OWNER))
    assert await store.default_num() == "2"
    await run(mods, OWNER, "likeff bd 14160011100", "likeff")
    assert len(seen) == 2 and seen[1]["raw"] == f"uid=14160011100&server_name=BD&key={SECRET}"   # API 2 only


# ── 14-16: owner list & permissions ─────────────────────────────────────────
async def test_owner_api_list_format_and_empty_state(env):
    mods, scr, seen, base = env
    await run(mods, OWNER, "/autolikeapilist", "autolikeapilist")
    assert LANG["apl_empty_title"] in scr.sent[-1][0]
    u1, u2 = f"{base}?uid={{uid}}&region={{region}}", f"{base}?uid={{uid}}&server_name={{server}}&key={SECRET}"
    await add_api(env, 1, "?uid={uid}&region={region}"); await add_api(env, 2, "?uid={uid}&server_name={server}&key=" + SECRET)
    await run(mods, OWNER, "autolikeapilist", "autolikeapilist")                    # no slash
    body, kbd = scr.sent[-1]
    from utils.formatters import esc
    assert LANG["apl_title"] in body and esc(u1) in body and esc(u2) in body       # full URLs (owner)
    assert LANG["apl_api"].format(1) in body and LANG["apl_api"].format(2) in body
    assert body.count(f"{LANG['kv_default']}: <b>{LANG['val_yes']}</b>") == 1
    assert body.count(f"{LANG['kv_default']}: <b>{LANG['val_no']}</b>") == 1
    assert LANG["apl_selected"].format(1) in body and LANG["apl_total"].format(2) in body
    assert body.count(LANG["st_active"]) == 2
    assert 'data="ad:2"' in kbd and 'data="ad:1"' not in kbd                       # button only for non-default
    # selecting a default edits the SAME message and moves the marker
    await raw(mods["owner"].set_default_cb)(None, cb("ad:2", OWNER))
    ebody, ekbd = scr.edited[-1]
    assert LANG["apl_selected"].format(2) in ebody and 'data="ad:1"' in ekbd and 'data="ad:2"' not in ekbd
    # non-owners cannot use the callback
    await raw(mods["owner"].set_default_cb)(None, cb("ad:1", ADMIN))
    assert await store.default_num() == "2" and scr.answers[-1][1] is True


@pytest.mark.parametrize("user,label", [(USER, "unauthorized user"), (ADMIN, "admin")])
async def test_owner_only_command_refused_for_non_owners(env, user, label):
    mods, scr, seen, base = env
    await add_api(env, 1, "?uid={uid}&region={region}")
    scr.sent.clear()
    await run(mods, user, "/autolikeapilist", "autolikeapilist")
    await run(mods, user, "autolikeapilist", "autolikeapilist")
    out = scr.text()
    assert out.count(LANG["err_owner_only"]) == 2, label
    assert "127.0.0.1" not in out and SECRET not in out and LANG["apl_title"] not in out


async def test_admin_commands_refused_for_unauthorized_users(env):
    mods, scr, seen, base = env
    await run(mods, USER, "/likeff ind 14160011100", "likeff")
    await run(mods, USER, "addautolikeapi 1 https://a.io/l?uid={uid}&region={region}", "addautolikeapi")
    assert scr.sent[0][0] == scr.sent[1][0] and LANG["err_admin_only"] in scr.sent[0][0]
    assert await store.list_apis() == [] and seen == []


# ── 17: owner unlimited, admins limited ─────────────────────────────────────
async def test_owner_has_no_cooldown_or_daily_limit_but_admin_does(env):
    mods, scr, seen, base = env
    await add_api(env, 1, "?uid={uid}&region={region}")
    for _ in range(config.DAILY_LIMIT + 4):                                         # 9 in a row
        await run(mods, OWNER, "likeff ind 14160011100", "likeff")
    assert len(seen) == config.DAILY_LIMIT + 4
    assert all(LANG["lf_ok_title"] in b for b, _ in scr.edited[-9:])
    scr.sent.clear(); scr.edited.clear(); seen.clear()
    await run(mods, ADMIN, "likeff ind 14160011100", "likeff")                      # admin: first ok …
    await run(mods, ADMIN, "likeff ind 14160011100", "likeff")                      # … then cooldown
    assert len(seen) == 1 and LANG["like_cooldown"].split("{0}")[-1].strip()[:6] in scr.sent[-1][0]
    for _ in range(config.DAILY_LIMIT):
        await db._run("UPDATE requests SET created_at=created_at-100 WHERE user_id=?", (ADMIN,))
        await run(mods, ADMIN, "likeff ind 14160011100", "likeff")
    assert len(seen) == config.DAILY_LIMIT                                          # daily limit stopped the admin
    assert str(config.DAILY_LIMIT) in scr.sent[-1][0]


async def test_old_like_command_is_gone_and_stats_still_work(env):
    mods, scr, seen, base = env
    assert not hasattr(mods["admin"], "like_cmd") and "like" not in mods
    s = await db.stats()
    assert set(s) == {"users", "total", "success", "failed", "today"}


# ── command filter details ───────────────────────────────────────────────────
async def test_command_filter_variants():
    f = command_any("likeff")
    for text in ("/likeff ind 1", "likeff ind 1", "LIKEFF ind 1", "/Likeff ind 1", "  likeff   ind   1 "):
        m = msg(1, text); assert await f(None, m) is True and m.command[0] == "likeff" and m.command[1:] == ["ind", "1"]
    for text in ("likeffx ind 1", "hello likeff", "/like ind 1", ""):
        assert await f(None, msg(1, text)) is False
    fa = command_any("addautolikeapi"); m = msg(1, "addautolikeapi 3 https://a.io/l?x=1&uid={uid}&region={region}&k=v")
    assert await fa(None, m) and m.cmd_rest == "3 https://a.io/l?x=1&uid={uid}&region={region}&k=v"


# ── 18: persistence / corruption / compatibility ─────────────────────────────
async def test_config_survives_restart(env):
    mods, scr, seen, base = env
    await add_api(env, 1, "?uid={uid}&region={region}"); await add_api(env, 2, "?uid={uid}&server_name={server}")
    await raw(mods["owner"].set_default_cb)(None, cb("ad:2", OWNER))
    await db.close(); db._lang_cache.clear(); await db.connect()                 # "restart"
    assert [a.num for a in await store.list_apis()] == ["1", "2"] and await store.default_num() == "2"
    await run(mods, OWNER, "likeff ind 14160011100", "likeff")
    assert seen[-1]["raw"] == "uid=14160011100&server_name=IND"
    s2 = ApiStore(db); assert (await s2.get_default()).num == "2"                 # a fresh store object too


async def test_corrupt_config_is_backed_up_not_lost_and_unrelated_data_preserved(env):
    mods, scr, seen, base = env
    await db.set_setting("other_feature", "keep-me"); await db.set_lang(5, "hi")
    await db.set_setting(KEY, "{this is not json")
    assert await store.list_apis() == [] and await store.get_default() is None     # graceful read
    await run(mods, OWNER, "likeff ind 14160011100", "likeff")                    # graceful: "no default api"
    assert has(scr.sent[-1][0], LANG["likeff_no_api"])
    await add_api(env, 1, "?uid={uid}&region={region}")
    rows = await db._run("SELECT key,value FROM settings", fetch="all")
    backups = [r for r in rows if r["key"].startswith(KEY + ".corrupt.")]
    assert len(backups) == 1 and backups[0]["value"] == "{this is not json"
    assert (await db.get_setting("other_feature")) == "keep-me" and await db.get_lang(5) == "hi"
    assert [a.num for a in await store.list_apis()] == ["1"]


async def test_unknown_keys_and_entries_in_document_are_preserved(env):
    mods, scr, seen, base = env
    doc = {"autolike_apis": {"9": {"url": "https://a.io/l?uid={uid}&region={region}", "enabled": False, "note": "x"},
                             "bad": "junk"}, "default_autolike_api": "9", "future_field": [1, 2]}
    await db.set_setting(KEY, json.dumps(doc))
    assert await store.get_default() is None                                       # disabled default is not usable
    await add_api(env, 1, "?uid={uid}&region={region}")
    saved = json.loads(await db.get_setting(KEY))
    assert saved["future_field"] == [1, 2] and saved["autolike_apis"]["bad"] == "junk" and saved["autolike_apis"]["9"]["note"] == "x"
    assert saved["default_autolike_api"] == "1"                                    # unusable default replaced by first usable


async def test_existing_database_files_upgrade_without_touching_old_tables(tmp_path):
    p = str(tmp_path / "old.db")
    c = sqlite3.connect(p)
    c.executescript("""CREATE TABLE users (user_id INTEGER PRIMARY KEY, lang TEXT, first_name TEXT, username TEXT, first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL);
    CREATE TABLE requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, uid TEXT NOT NULL, region TEXT NOT NULL, status TEXT NOT NULL, created_at INTEGER NOT NULL);
    INSERT INTO users VALUES (1,'bn','A','a',1,1); INSERT INTO requests (user_id,uid,region,status,created_at) VALUES (1,'123456','IND','success',5);""")
    c.commit(); c.close()
    d = Database(p); await d.connect()
    assert await d.get_lang(1) == "bn" and (await d.stats())["total"] == 1
    await d.set_setting("k", "v"); assert await d.get_setting("k") == "v"
    await d.close()
