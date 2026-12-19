import asyncio
import importlib
import types

import pytest
from pyrogram.enums import MessageEntityType as T, ParseMode
from pyrogram.errors import (BadRequest, FloodWait, InputUserDeactivated, PeerIdInvalid, UserIsBlocked)
from pyrogram.types import MessageEntity
from pyrogram.types.messages_and_media.message import Str

from database import db
from modules import ALL_MODULES
from tests.helpers import Screen, msg

OWNER, USER = 999, 7
bc = None


def S(text, *ents):
    """A real pyrogram Str with entities, as Telegram would deliver it."""
    return Str(text).init([MessageEntity(type=t, offset=o, length=l) for t, o, l in ents])


def raw(fn): return getattr(fn, "__wrapped__", fn)


def owner_msg(text=None, caption=None, reply=None):
    m = types.SimpleNamespace(
        id=1, chat=types.SimpleNamespace(id=OWNER), text=text, caption=caption, reply_to_message=reply,
        entities=getattr(text, "entities", None), caption_entities=getattr(caption, "entities", None),
        from_user=types.SimpleNamespace(id=OWNER, first_name="Owner", username="o"))
    return m


class Source:
    """Stands in for the message being copied / forwarded."""
    empty = False
    def __init__(self, behave=None):
        self.chat = types.SimpleNamespace(id=OWNER); self.id = 55; self.calls = []; self.behave = behave or {}

    async def _go(self, kind, uid, **kw):
        self.calls.append((kind, uid, kw))
        b = self.behave.get(uid)
        if isinstance(b, list):
            b = b.pop(0) if b else None
        if b is not None:
            raise b
    async def copy(self, uid, **kw): await self._go("copy", uid, **kw)
    async def forward(self, uid, **kw): await self._go("forward", uid, **kw)


class FakeClient:
    def __init__(self, behave=None):
        self.sent, self.behave = [], behave or {}
    async def send_message(self, uid, text, **kw):
        self.sent.append((uid, text, kw))
        b = self.behave.get(uid)
        if isinstance(b, list):
            b = b.pop(0) if b else None
        if b is not None:
            raise b


@pytest.fixture
async def env(tmp_path, monkeypatch):
    global bc
    db.path = str(tmp_path / "b.db"); await db.connect(); db._lang_cache.clear()
    mods = {m: importlib.import_module(f"modules.{m}") for m in ALL_MODULES}
    bc = mods["broadcast"]
    scr = Screen()
    import utils.decorators as deco
    for m in [*mods.values(), deco]:
        for n, f in (("send_screen", scr.send), ("edit_screen", scr.edit), ("answer", scr.answer)):
            if hasattr(m, n): setattr(m, n, f)
    slept = []
    real_sleep = asyncio.sleep
    async def fake_sleep(t, *a): slept.append(t); await real_sleep(0)
    monkeypatch.setattr(bc.asyncio, "sleep", fake_sleep)
    bc._running = False
    for uid in (1, 2, 3, 4, 5, 6):
        await db.touch_user(uid, f"u{uid}", "")
    yield mods, scr, slept
    await db.close()


async def finish():
    await asyncio.gather(*list(bc._tasks))


# ── what gets broadcast: formatting is preserved ─────────────────────────────
def bc_parse(m):
    import modules.broadcast as b
    return b.parse_request(m)


def ents(req):
    return [(e.type, e.offset, e.length) for e in req["entities"]]


def test_formatted_text_keeps_every_style_and_emoji():
    t = "/broadcast bold ital spo strike quote 😀 plain"
    e = [(T.BOT_COMMAND, 0, 10), (T.BOLD, 11, 4), (T.ITALIC, 16, 4), (T.SPOILER, 21, 3), (T.STRIKETHROUGH, 25, 6), (T.BLOCKQUOTE, 32, 5)]
    req = bc_parse(owner_msg(text=S(t, *e)))
    assert req["mode"] == "text" and req["text"] == "bold ital spo strike quote 😀 plain"
    assert ents(req) == [(T.BOLD, 0, 4), (T.ITALIC, 5, 4), (T.SPOILER, 10, 3), (T.STRIKETHROUGH, 14, 6), (T.BLOCKQUOTE, 21, 5)]
    assert req["text"][0:4] == "bold" and req["text"][21:26] == "quote"       # offsets really line up with the new text


def test_entities_after_an_emoji_use_utf16_offsets():
    # "😀" is 2 UTF-16 units: an entity after it is shifted by 2 in Telegram's numbering
    t = "/broadcast 😀 hi"
    req = bc_parse(owner_msg(text=S(t, (T.BOLD, 11 + 3, 2))))                   # "hi": 11 prefix + 2 (emoji) + 1 (space)
    assert req["text"] == "😀 hi" and ents(req) == [(T.BOLD, 3, 2)]


def test_literal_angle_brackets_and_ampersands_stay_literal():
    t = "/broadcast 5 < 6 & <news> <b>not bold</b>"
    req = bc_parse(owner_msg(text=S(t)))
    assert req["text"] == "5 < 6 & <news> <b>not bold</b>" and req["entities"] == []   # no HTML parsing anywhere


def test_entity_overlapping_the_command_is_trimmed_and_trailing_space_removed():
    req = bc_parse(owner_msg(text=S("/broadcast hello   ", (T.BOLD, 0, 16))))             # bold covers command + "hello"
    assert req["text"] == "hello" and ents(req) == [(T.BOLD, 0, 5)]


def test_no_slash_and_bot_username_forms():
    assert bc_parse(owner_msg(text=S("broadcast hello")))["text"] == "hello"
    assert bc_parse(owner_msg(text=S("/broadcast@mybot hello")))["text"] == "hello"
    assert bc_parse(owner_msg(text=S("/broadcast")))["mode"] == "none"
    assert bc_parse(owner_msg(text=S("  /BROADCAST   spaced  ")))["text"] == "spaced"


def test_reply_copy_forward_and_missing_reply():
    src = Source()
    r = bc_parse(owner_msg(text=S("/broadcast"), reply=src))
    assert (r["mode"], r["forward"], r["source"]) == ("copy", False, src)
    r = bc_parse(owner_msg(text=S("broadcast forward"), reply=src))
    assert (r["mode"], r["forward"]) == ("copy", True)
    for flag in ("-f", "--forward", "FORWARD"):
        assert bc_parse(owner_msg(text=S(f"/broadcast {flag}"), reply=src))["forward"] is True
    assert bc_parse(owner_msg(text=S("/broadcast forward")))["mode"] == "forward_no_reply"
    assert bc_parse(owner_msg(text=S("/broadcast forwarded news")))["mode"] == "text"      # not a flag


def test_media_with_caption_command():
    m = owner_msg(caption=S("/broadcast Big <news>", (T.BOLD, 11, 3)))
    r = bc_parse(m)
    assert r["mode"] == "caption" and r["text"] == "Big <news>" and ents(r) == [(T.BOLD, 0, 3)]
    r = bc_parse(owner_msg(caption=S("/broadcast")))
    assert r["mode"] == "caption" and r["text"] == ""                      # media only, caption removed


# ── delivery: media/stickers/etc. via copy & forward; errors classified ──────
async def test_deliver_copy_forward_caption_text_modes(env):
    src, c = Source(), FakeClient()
    assert await bc.deliver(c, 1, {"mode": "copy", "forward": False, "source": src}) == "sent"
    assert await bc.deliver(c, 2, {"mode": "copy", "forward": True, "source": src}) == "sent"
    ent = [MessageEntity(type=T.BOLD, offset=0, length=2)]
    assert await bc.deliver(c, 3, {"mode": "caption", "text": "hi", "entities": ent, "source": src}) == "sent"
    assert await bc.deliver(c, 4, {"mode": "caption", "text": "", "entities": [], "source": src}) == "sent"
    assert await bc.deliver(c, 5, {"mode": "text", "text": "x 😀 s <b>", "entities": ent}) == "sent"
    assert [(k, u) for k, u, _ in src.calls] == [("copy", 1), ("forward", 2), ("copy", 3), ("copy", 4)]
    assert src.calls[0][2] == {}                                            # original caption/formatting untouched
    assert src.calls[2][2] == {"caption": "hi", "caption_entities": ent, "parse_mode": ParseMode.DISABLED}
    assert src.calls[3][2]["caption"] == "" and src.calls[3][2]["caption_entities"] is None
    uid, text, kw = c.sent[0]
    assert text == "x 😀 s <b>" and kw["entities"] == ent and kw["parse_mode"] == ParseMode.DISABLED   # entities kept, no HTML parsing


@pytest.mark.parametrize("exc,expected,remembered", [
    (UserIsBlocked(), "unreachable", True), (InputUserDeactivated(), "unreachable", True), (PeerIdInvalid(), "unreachable", True),
    (BadRequest("MESSAGE_TOO_LONG"), "failed", False), (RuntimeError("boom"), "failed", False)])
async def test_deliver_error_classes(env, exc, expected, remembered):
    src = Source({3: exc})
    assert await bc.deliver(FakeClient(), 3, {"mode": "copy", "forward": False, "source": src}) == expected
    assert (3 not in await db.broadcast_targets()) is remembered


async def test_floodwait_is_waited_out_then_delivered(env):
    mods, scr, slept = env
    src = Source({1: [FloodWait(value=7)]})
    assert await bc.deliver(FakeClient(), 1, {"mode": "copy", "forward": False, "source": src}) == "sent"
    assert 8 in slept and len(src.calls) == 2


async def test_floodwait_that_keeps_coming_gives_up_without_crashing(env):
    src = Source({1: [FloodWait(value=1)] * 5})
    assert await bc.deliver(FakeClient(), 1, {"mode": "copy", "forward": False, "source": src}) == "failed"


# ── the whole command ────────────────────────────────────────────────────────
async def test_full_broadcast_counts_remembers_blocked_and_skips_them_next_time(env):
    mods, scr, slept = env
    src = Source({2: UserIsBlocked(), 3: [FloodWait(value=2)], 4: BadRequest("X"), 5: PeerIdInvalid()})
    await raw(bc.broadcast_cmd)(FakeClient(), owner_msg(text=S("/broadcast"), reply=src))
    await finish()
    summary = scr.edited[-1][0]
    assert [u for _, u, _ in src.calls if u in (1, 6)] == [1, 6]
    from utils.formatters import fmt_int
    import strings
    L = strings.get_string("en")
    for label, value in (("bc_total", 6), ("bc_sent", 3), ("bc_blocked", 2), ("bc_failed", 1)):
        assert f"<td><b>{L[label]}</b></td><td>{value}</td>" in summary, label
    assert sorted(await db.broadcast_targets()) == [1, 3, 4, 6]           # 2 and 5 are remembered as unreachable
    src.calls.clear()
    await raw(bc.broadcast_cmd)(FakeClient(), owner_msg(text=S("/broadcast"), reply=src))
    await finish()
    assert sorted(u for _, u, _ in src.calls) == [1, 3, 4, 6]              # not retried
    await db.touch_user(2, "u2", "")                                       # a blocked user comes back
    assert 2 in await db.broadcast_targets()


async def test_text_broadcast_end_to_end_and_progress_message(env, monkeypatch):
    mods, scr, slept = env
    monkeypatch.setattr(bc, "PROGRESS_EVERY", 2)
    c = FakeClient()
    t = "/broadcast hello world 😀 a<b"
    await raw(bc.broadcast_cmd)(c, owner_msg(text=S(t, (T.BOLD, 17, 5))))
    await finish()
    assert [u for u, _, _ in c.sent] == [1, 2, 3, 4, 5, 6]
    assert all(text == "hello world 😀 a<b" and [(e.type, e.offset, e.length) for e in kw["entities"]] == [(T.BOLD, 6, 5)]
               for _, text, kw in c.sent)
    assert any("2" in b and "6" in b for b, _ in scr.edited[:-1])           # progress was edited in place
    assert "<table" in scr.edited[-1][0]                                    # final summary replaced it


async def test_owner_only_busy_empty_too_long_and_nobody(env):
    mods, scr, slept = env
    c = FakeClient()
    non_owner = owner_msg(text=S("/broadcast hi")); non_owner.from_user.id = USER
    await raw(mods["broadcast"].broadcast_cmd)(c, non_owner)
    assert c.sent == [] and not bc._tasks
    await raw(bc.broadcast_cmd)(c, owner_msg(text=S("/broadcast")))                          # usage
    import strings; L = strings.get_string("en")
    assert L["bc_usage_title"].split("<code>")[0] in scr.sent[-1][0]
    await raw(bc.broadcast_cmd)(c, owner_msg(text=S("/broadcast forward")))                  # forward w/o reply
    assert L["bc_forward_needs_reply"][:5] in scr.sent[-1][0]
    await raw(bc.broadcast_cmd)(c, owner_msg(text=S("/broadcast " + "x" * 5000)))
    assert c.sent == []
    bc._running = True
    await raw(bc.broadcast_cmd)(c, owner_msg(text=S("/broadcast hi")))
    assert c.sent == []
    bc._running = False
    for uid in (1, 2, 3, 4, 5, 6): await db.mark_unreachable(uid, "blocked")
    await raw(bc.broadcast_cmd)(c, owner_msg(text=S("/broadcast hi")))
    assert c.sent == [] and not bc._tasks


async def test_running_flag_is_always_released(env):
    src = Source({u: RuntimeError("x") for u in range(1, 7)})
    await raw(bc.broadcast_cmd)(FakeClient(), owner_msg(text=S("/broadcast"), reply=src))
    await finish()
    assert bc._running is False
