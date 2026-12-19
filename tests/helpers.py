"""Shared fakes: a mock Autolike provider (NOT a real Free Fire API) and a fake Telegram layer."""
import asyncio
import types

from aiohttp import web

import config
from core import like_api

SECRET = "SANTANU"
BAD_JSON = {  # uid -> behaviour
}


def player(given, before, after, nick="ZEXXY⁰³³⁶²", level=3, region="IND", uid=14160011100):
    return {"LikesGivenByAPI": given, "LikesafterCommand": after, "LikesbeforeCommand": before,
            "PlayerNickname": nick, "Level": level, "Region": region, "UID": uid}


FLAKY = {"count": 0}


async def start_mock():
    seen = []
    FLAKY["count"] = 0

    async def like(request):
        seen.append({"raw": request.query_string, "q": dict(request.query)})
        uid = request.query.get("uid")
        region = request.query.get("server_name") or request.query.get("region") or "?"
        if uid == "14160011100": return web.json_response(player(100, 8533, 8633, region=region.upper()))
        if uid == "14160011101": return web.json_response(player(0, 8633, 8633, region=region.upper()))
        if uid == "14160011102": return web.Response(status=500, text="boom " + SECRET)
        if uid == "14160011103": return web.Response(text="<html>not json</html>")
        if uid == "14160011104": return web.json_response({"error": "uid not found"})
        if uid == "14160011105": await asyncio.sleep(5)
        if uid == "14160011106": return web.json_response(player(7, 1, 8, nick="<b>&Evil</b>"))
        if uid == "14160011107": return web.json_response(player(50, 8533, 8583, region=region.upper()))     # partial
        if uid == "14160011108":                                                                            # fails once, then works
            FLAKY["count"] += 1
            if FLAKY["count"] == 1: return web.Response(status=503, text="warming up")
            return web.json_response(player(100, 8533, 8633, region=region.upper()))
        if uid == "14160011109":                                                                            # slow but fine
            await asyncio.sleep(0.3); return web.json_response(player(100, 8533, 8633))
        if uid == "14160011110": return web.json_response(player(100, 8533, 8633, region=region.upper()))  # second job
        return web.json_response({"error": "unknown"})

    app = web.Application(); app.router.add_get("/like", like)
    runner = web.AppRunner(app); await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0); await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, port, seen


def msg(user, text, chat=None):
    return types.SimpleNamespace(
        id=1, chat=types.SimpleNamespace(id=chat or user), text=text,
        from_user=types.SimpleNamespace(id=user, first_name="T", username="t"))


class Screen:
    """Records what the bot would send/edit."""
    def __init__(self):
        self.sent, self.edited, self.answers = [], [], []
        self.sent_photos, self.edited_photos = [], []

    def text(self):
        return " ".join(b + k for b, k in self.sent + self.edited)

    async def send(self, client, chat, body, kb="", photo=None, reply_to=None):
        self.sent.append((body, kb)); self.sent_photos.append(photo); return types.SimpleNamespace(id=len(self.sent))

    async def edit(self, target, body, kb="", photo=None):
        self.edited.append((body, kb)); self.edited_photos.append(photo); return True

    async def answer(self, cbq, text="", alert=False):
        self.answers.append((text, alert))


import re as _re

EMOJI_RE = _re.compile(
    "[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u26FF\u2705\u2728\u274c\u274e\u2753-\u2757\u2795-\u2797"
    "\u27b0\u27bf\u2b50\u2b55\u2934\u2935\u3030\u303d\ufe0f\u200d\u20e3]")


def build_all_screens(code: str) -> list:
    """Every (body, keyboard) the bot can produce, in one language."""
    import strings
    from core.api_store import ApiEntry
    from core.like_api import ApiUrlError, LikeResult
    from utils import screens
    lang = strings.get_string(code)
    ok = LikeResult("success", "ZEXXY⁰³³⁶²", "3", "IND", "14160011100", 8533, 8633, 100)
    zero = LikeResult("no_likes", "ZEXXY", "3", "IND", "14160011100", 8633, 8633, 0)
    job = {"uid": "1234567890", "region": "IND", "target": 100, "assigned_to": 123456789, "position": 1,
           "time": "04:00", "added_by": "Owner"}
    out = [
        screens.welcome(lang, 1, "A"), screens.help_menu(lang, 1, "A"), screens.help_menu(lang, 1, "A", True, True),
        screens.language_menu(lang, code, "h"), screens.language_menu(lang, code, "p"),
        screens.regions(lang), screens.ping(lang, 12.3, 4000, True), screens.stats(lang, dict(users=1, total=2, today=1, success=1, failed=1)),
        screens.processing(lang, "14160011100", "IND"), screens.likeff_usage(lang), screens.likeff_result(lang, ok), screens.likeff_result(lang, zero),
        screens.addapi_usage(lang), screens.addapi_saved(lang, "1", "https://a.io/l?uid={uid}&region={region}&key=S", "added", True),
        screens.addapi_unchanged(lang, "1"), screens.addapi_duplicate(lang, "1", "abcd1234"), screens.addapi_cancelled(lang),
        screens.addapi_bad_url(lang, ApiUrlError("no_uid")), screens.addapi_bad_url(lang, ApiUrlError("placeholder", "{x}")),
        screens.apilist(lang, [ApiEntry("1", "https://a.io/l?uid={uid}&region={region}"), ApiEntry("2", "https://b.io/l?uid={uid}&server_name={server}", False)], "1"),
        screens.apilist(lang, [], None),
        screens.autolike_usage(lang), screens.autolike_saved(lang, job, True, screens.autolike_notice(lang, True)),
        screens.autolike_saved(lang, {**job, "assigned_to": None}, False, screens.autolike_notice(lang, False, "blocked")),
        screens.autolike_saved(lang, job, True, screens.autolike_notice(lang, False, invalid_id="abc")),
        (screens.autolike_notify_assigned(lang, job), ""), (screens.autolike_notify_delivered(lang, job, ok, "success"), ""),
        (screens.autolike_notify_delivered(lang, job, ok, "partial"), ""),
        screens.broadcast_usage(lang), screens.broadcast_progress(lang, 5, 10), screens.broadcast_summary(lang, 10, 7, 2, 1, 65.4),
    ] + [screens.help_category(lang, c) for c in ("info", "settings", "admin", "owner")]
    for k, fmt in [("like_bad_region", ("X",)), ("like_bad_uid", (6, 12)), ("like_cooldown", (9,)), ("like_daily_limit", (5,)), ("like_busy", ()),
                   ("like_timeout", ()), ("like_unreachable", ()), ("like_api_error", (500,)), ("like_bad_response", ()), ("like_empty_response", ()),
                   ("err_generic", ()), ("err_owner_only", ()), ("err_admin_only", ()), ("likeff_no_api", ()), ("addapi_bad_num", ()),
                   ("al_bad_target", (100000,)), ("bc_busy", ()), ("bc_nobody", ()), ("bc_too_long", (4096,)), ("bc_forward_needs_reply", ())]:
        out.append(screens.error(lang, k, *fmt))
    return out


async def matching_handlers(text: str, private: bool = True, user_id: int = 1) -> list:
    """Names of every registered MESSAGE handler whose filters accept this text."""
    import importlib
    from pyrogram.enums import ChatType
    from pyrogram.handlers import MessageHandler
    from core.client import bot
    from modules import ALL_MODULES
    for m in ALL_MODULES:
        importlib.import_module(f"modules.{m}")
    msg_ = types.SimpleNamespace(
        id=1, text=text, caption=None, reply_to_message=None, command=None, media=None, service=None,
        from_user=types.SimpleNamespace(id=user_id, is_bot=False, first_name="x", username="x"),
        chat=types.SimpleNamespace(id=user_id, type=ChatType.PRIVATE if private else ChatType.SUPERGROUP))
    client = types.SimpleNamespace(me=types.SimpleNamespace(username="mybot"))
    names = []
    for group in bot.dispatcher.groups.values():
        for h in group:
            if isinstance(h, MessageHandler) and (h.filters is None or await h.filters(client, msg_)):
                names.append(h.callback.__name__)
    return names
