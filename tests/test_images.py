import importlib
import types

import pytest
from pyrogram.errors import BadRequest

import config
from database import db
from modules import ALL_MODULES
from tests.helpers import Screen, msg
from utils import helpers


@pytest.fixture
async def env(tmp_path):
    db.path = str(tmp_path / "i.db"); await db.connect(); db._lang_cache.clear()
    helpers._bad_images.clear()
    mods = {m: importlib.import_module(f"modules.{m}") for m in ALL_MODULES}
    scr = Screen()
    for m in mods.values():
        for n, f in (("send_screen", scr.send), ("edit_screen", scr.edit), ("answer", scr.answer)):
            if hasattr(m, n): setattr(m, n, f)
    yield mods, scr
    helpers._bad_images.clear(); await db.close()


def raw(fn): return getattr(fn, "__wrapped__", fn)


def cbq(data, uid=5):
    return types.SimpleNamespace(data=data, from_user=types.SimpleNamespace(id=uid, first_name="Ana", username=""),
                                 message=types.SimpleNamespace(id=1, chat=types.SimpleNamespace(id=uid)))


async def test_start_and_plain_start_send_the_start_photo(env):
    mods, scr = env
    for text in ("/start", "start"):
        await raw(mods["start"].start_cmd)(None, msg(5, text))
    assert scr.sent_photos == ["https://files.catbox.moe/jgt2vm.png"] * 2
    assert scr.sent[0] == scr.sent[1] or scr.sent[0][0] == scr.sent[1][0]
    assert "ʜᴇʏ" in scr.sent[0][0] or "hey" in scr.sent[0][0].lower()


async def test_home_and_help_screens_keep_the_photo(env):
    mods, scr = env
    await raw(mods["start"].home_cb)(None, cbq("home"))
    await raw(mods["help"].help_cb)(None, cbq("help"))
    await raw(mods["help"].help_category_cb)(None, cbq("hc:info"))
    assert scr.edited_photos == [config.START_PHOTOS[0]] * 3


async def test_ping_uses_its_own_image_for_send_and_edit(env):
    mods, scr = env
    await raw(mods["misc"].ping_cmd)(None, msg(5, "/ping"))
    assert scr.sent_photos == [config.PING_IMG_URL] and scr.edited_photos == [config.PING_IMG_URL]
    assert config.PING_IMG_URL != config.START_PHOTOS[0]
    assert "ms" in scr.edited[-1][0]                                       # real latency number shown


async def test_ping_image_can_be_disabled(env, monkeypatch):
    mods, scr = env
    monkeypatch.setattr(config, "PING_IMG_URL", None)
    await raw(mods["misc"].ping_cmd)(None, msg(5, "/ping"))
    assert scr.sent_photos == [None] and scr.edited_photos == [None]


def test_image_config_parsing(monkeypatch):
    monkeypatch.setenv("START_PHOTOS", "https://a.io/1.png, not-a-url ,https://a.io/2.png")
    monkeypatch.setenv("PING_IMG_URL", "none")
    assert config._image_list("START_PHOTOS", ["x"]) == ["https://a.io/1.png", "https://a.io/2.png"]
    assert config._image_url("PING_IMG_URL", "https://d.io/p.jpg") is None
    monkeypatch.delenv("PING_IMG_URL")
    assert config._image_url("PING_IMG_URL", "https://d.io/p.jpg") == "https://d.io/p.jpg"
    monkeypatch.setenv("START_PHOTOS", "")
    assert config._image_list("START_PHOTOS", ["https://d.io/s.png"]) == ["https://d.io/s.png"]


# ── an unavailable image never breaks the message ────────────────────────────
class FakeClient:
    def __init__(self, reject_images=True):
        self.reject, self.sent, self.edited = reject_images, [], []

    async def send_rich_message(self, chat_id, rich_message, **kw):
        if self.reject and "<img" in rich_message.html:
            raise BadRequest("WEBPAGE_MEDIA_EMPTY")
        self.sent.append(rich_message.html); return types.SimpleNamespace(id=1)

    async def edit_message_text(self, chat_id, message_id, rich_message, **kw):
        if self.reject and "<img" in rich_message.html:
            raise BadRequest("WEBPAGE_MEDIA_EMPTY")
        self.edited.append(rich_message.html)


async def test_unavailable_image_falls_back_to_text_and_is_skipped_afterwards():
    helpers._bad_images.clear()
    c = FakeClient()
    url = "https://files.catbox.moe/jgt2vm.png"
    msg_ = await helpers.send_screen(c, 1, "<p>hello</p>", "<tg-button-row></tg-button-row>", url)
    assert msg_ is not None and len(c.sent) == 1 and "<img" not in c.sent[0] and "hello" in c.sent[0]
    assert "<tg-button-row>" in c.sent[0]                                   # buttons survived
    assert helpers.start_photo() is None                                    # remembered as broken…
    helpers._bad_images[url] = 0                                            # …until the memo expires
    assert helpers.start_photo() == url
    helpers._bad_images.clear()


async def test_unavailable_image_on_edit_falls_back_too():
    helpers._bad_images.clear()
    c = FakeClient()
    target = types.SimpleNamespace(id=7, chat=types.SimpleNamespace(id=1), _client=c)
    ok = await helpers.edit_screen(target, "<p>pong</p>", "", "https://files.catbox.moe/ddzvc0.jpg")
    assert ok and len(c.edited) == 1 and "<img" not in c.edited[0] and "pong" in c.edited[0]
    helpers._bad_images.clear()


async def test_working_image_is_sent_with_the_message():
    c = FakeClient(reject_images=False)
    await helpers.send_screen(c, 1, "<p>hi</p>", "", "https://files.catbox.moe/jgt2vm.png")
    assert "jgt2vm.png" in c.sent[0] and "hi" in c.sent[0]
