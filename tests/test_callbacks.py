import importlib
import types

import pytest

from modules import ALL_MODULES


@pytest.fixture
async def env(tmp_path):
    from database import db
    db.path = str(tmp_path / "c.db"); await db.connect(); db._lang_cache.clear()
    mods = {m: importlib.import_module(f"modules.{m}") for m in ALL_MODULES}
    log = {"edits": [], "answers": [], "sent": []}

    async def edit(target, body, kb="", photo=None):
        log["edits"].append((body, kb)); return True

    async def send(client, chat, body, kb="", photo=None, reply_to=None):
        log["sent"].append((body, kb)); return types.SimpleNamespace(id=1)

    async def answer(cbq, text="", alert=False):
        log["answers"].append((text, alert))

    import utils.decorators as deco
    for m in [*mods.values(), deco]:
        for n, f in (("edit_screen", edit), ("send_screen", send), ("answer", answer)):
            if hasattr(m, n): setattr(m, n, f)
    yield mods, db, log
    await db.close()


def cbq(data, uid=5, has_msg=True):
    return types.SimpleNamespace(
        data=data, from_user=types.SimpleNamespace(id=uid, first_name="Ana", username="a"),
        message=types.SimpleNamespace(id=1, chat=types.SimpleNamespace(id=uid)) if has_msg else None)


def raw(fn):
    return getattr(fn, "__wrapped__", fn)


def test_every_module_loads_and_handlers_register():
    from core.client import bot
    for m in ALL_MODULES:
        importlib.import_module(f"modules.{m}")
    handlers = sum(len(v) for v in bot.dispatcher.groups.values())
    assert handlers >= 14


async def test_language_switch_applies_everywhere_and_persists(env):
    mods, db, log = env
    await raw(mods["language"].set_language_cb)(None, cbq("sl:hi:h"))
    assert log["answers"][-1][0] == "भाषा बदल दी गई।"
    assert await db.get_lang(5) == "hi"
    # new language is used right away on the language screen, and on help/home afterwards
    assert "भाषा" in log["edits"][-1][0] and "➲ हिन्दी" in log["edits"][-1][1]
    await raw(mods["help"].help_cb)(None, cbq("help"))
    assert "सहायता और आदेश" in log["edits"][-1][0]
    await raw(mods["start"].home_cb)(None, cbq("home"))
    assert "नमस्ते" in log["edits"][-1][0]
    # same language again -> friendly toast, no edit
    n = len(log["edits"])
    await raw(mods["language"].set_language_cb)(None, cbq("sl:hi:h"))
    assert len(log["edits"]) == n and log["answers"][-1][0] == "यही आपकी वर्तमान भाषा है।"
    # invalid code handled
    await raw(mods["language"].set_language_cb)(None, cbq("sl:zz:h"))
    assert log["answers"][-1][1] is True


async def test_back_buttons_follow_origin(env):
    mods, db, log = env
    await raw(mods["language"].show_language_cb)(None, cbq("lg:p"))
    assert 'data="help"' in log["edits"][-1][1] and 'data="home"' not in log["edits"][-1][1]
    await raw(mods["language"].show_language_cb)(None, cbq("lg:h"))
    assert 'data="home"' in log["edits"][-1][1]


async def test_help_categories_and_bad_category(env):
    mods, db, log = env
    for c in ("info", "settings"):
        await raw(mods["help"].help_category_cb)(None, cbq(f"hc:{c}"))
        assert "<code>/" in log["edits"][-1][0]
    # admin / owner pages are refused for ordinary users, shown to the right people
    n = len(log["edits"])
    for c in ("admin", "owner"):
        await raw(mods["help"].help_category_cb)(None, cbq(f"hc:{c}"))
        assert len(log["edits"]) == n and log["answers"][-1][1] is True
    await raw(mods["help"].help_category_cb)(None, cbq("hc:admin", uid=555))
    assert "/likeff" in log["edits"][-1][0]
    await raw(mods["help"].help_category_cb)(None, cbq("hc:owner", uid=555))      # admin != owner
    assert log["answers"][-1][1] is True
    await raw(mods["help"].help_category_cb)(None, cbq("hc:owner", uid=999))
    assert "/autolikeapilist" in log["edits"][-1][0]
    n = len(log["edits"])
    await raw(mods["help"].help_category_cb)(None, cbq("hc:nope"))
    assert len(log["edits"]) == n and log["answers"][-1][1] is True


async def test_expired_and_unknown_callbacks_are_graceful(env):
    mods, db, log = env
    await raw(mods["help"].help_cb)(None, cbq("help", has_msg=False))
    assert log["answers"][-1][1] is True
    await raw(mods["callbacks"].unknown_cb)(None, cbq("totally-unknown"))
    assert log["answers"][-1][1] is True
    assert await mods["callbacks"]._unknown(None, None, cbq("totally-unknown")) is True
    assert await mods["callbacks"]._unknown(None, None, cbq("sl:en:h")) is False


async def test_owner_gate(env):
    mods, db, log = env
    m = types.SimpleNamespace(id=1, chat=types.SimpleNamespace(id=5), text="/stats",
                              from_user=types.SimpleNamespace(id=5, first_name="x", username=""))
    await raw(mods["owner"].stats_cmd)(None, m)
    assert "ᴏɴʟʏ ғᴏʀ ᴛʜᴇ ʙᴏᴛ ᴏᴡɴᴇʀ" in log["sent"][-1][0]
    m.from_user.id = 999
    await raw(mods["owner"].stats_cmd)(None, m)
    assert "ʙᴏᴛ sᴛᴀᴛɪsᴛɪᴄs" in log["sent"][-1][0]
