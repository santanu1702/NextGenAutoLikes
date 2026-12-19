"""Admin commands (owner + ADMIN_IDS): /likeff and /addautolikeapi.
Both work with or without the leading slash."""
import logging
import re
import secrets
import time

from pyrogram import filters
from pyrogram.types import CallbackQuery, Message

import config
from core import like_api
from core.api_store import store
from core.client import bot
from core.like_api import ApiUrlError, validate_api_url
from database import db
from utils import buttons as kb, screens
from utils.commands import command_any
from utils.decorators import admin_only, safe_handler
from utils.formatters import esc, plain
from utils.helpers import answer, edit_screen, send_screen
from utils.language import user_strings
from utils.permissions import is_admin, is_owner

log = logging.getLogger("FFLike.admin")
_UID_RE = re.compile(rf"^\d{{{config.UID_MIN_LEN},{config.UID_MAX_LEN}}}$")
_NUM_RE = re.compile(r"^\d{1,3}$")
_PENDING_TTL = 600
_pending: dict[str, tuple[int, str, str, float]] = {}      # token -> (user_id, num, url, expires)
_in_flight: set[int] = set()                               # one running /likeff per user

_ERROR_KEYS = {"timeout": "like_timeout", "unreachable": "like_unreachable", "empty": "like_empty_response",
               "bad_json": "like_bad_response", "bad_format": "like_bad_response", "bad_response": "like_bad_response"}


# ── /likeff ──────────────────────────────────────────────────────────────────
@bot.on_message(command_any("likeff") & ~filters.bot)
@safe_handler
@admin_only
async def likeff_cmd(client, message: Message):
    """Validate -> limits -> call ONLY the default API -> show the real result.

    The owner skips the bot's own cooldown and daily limit. Nothing here skips
    API-side limits, network timeouts or Telegram FloodWait handling."""
    user = message.from_user
    chat = message.chat.id
    lang = await user_strings(user.id)

    async def reply(screen):
        return await send_screen(client, chat, *screen, reply_to=message.id)

    args = message.command[1:]
    if len(args) != 2:
        return await reply(screens.likeff_usage(lang))
    region, uid = args[0].upper(), args[1].strip()
    if region not in config.REGIONS:
        return await reply(screens.error(lang, "like_bad_region", esc(region)[:20]))
    if not _UID_RE.match(uid):
        return await reply(screens.error(lang, "like_bad_uid", config.UID_MIN_LEN, config.UID_MAX_LEN))

    entry = await store.get_default()                 # the selected default API — never a random one
    if entry is None:
        return await reply(screens.error(lang, "likeff_no_api"))

    owner = is_owner(user.id)
    if user.id in _in_flight:
        return await reply(screens.error(lang, "like_busy"))
    if not owner:
        last = await db.last_request_ts(user.id)
        wait = int(config.COOLDOWN_SECONDS - (time.time() - last)) + 1 if last else 0
        if wait > 0:
            return await reply(screens.error(lang, "like_cooldown", wait))
        if config.DAILY_LIMIT and await db.successes_today(user.id) >= config.DAILY_LIMIT:
            return await reply(screens.error(lang, "like_daily_limit", config.DAILY_LIMIT))

    await db.touch_user(user.id, user.first_name, user.username or "")
    _in_flight.add(user.id)
    try:
        progress = await reply(screens.processing(lang, uid, region))
        try:
            result = await like_api.send_like(entry.url, uid, region)
            # a zero-like reply is stored as 'failed' (never counted as success)
            await db.add_request(user.id, uid, region, "success" if result.likes_added > 0 else "failed")
            screen = screens.likeff_result(lang, result, uid, region)
        except like_api.LikeApiError as e:
            log.warning("likeff request failed: %s (%s)", e.kind, e.detail)      # never the URL
            await db.add_request(user.id, uid, region, "error")
            key = _ERROR_KEYS.get(e.kind, "like_api_error")
            fmt = (e.status,) if isinstance(e, like_api.ApiHTTPError) else ()
            screen = screens.error(lang, key, *fmt)
        if progress is not None:
            await edit_screen(progress, *screen)
        else:
            await reply(screen)
    finally:
        _in_flight.discard(user.id)


# ── /addautolikeapi ──────────────────────────────────────────────────────────
def _purge() -> None:
    now = time.time()
    for t in [t for t, v in _pending.items() if v[3] < now]:
        _pending.pop(t, None)


@bot.on_message(command_any("addautolikeapi") & ~filters.bot)
@safe_handler
@admin_only
async def addapi_cmd(client, message: Message):
    lang = await user_strings(message.from_user.id)

    async def reply(screen):
        return await send_screen(client, message.chat.id, *screen, reply_to=message.id)

    # Everything after the number is the URL — taken whole, never split on & or =
    parts = message.cmd_rest.split(None, 1)
    if len(parts) != 2:
        return await reply(screens.addapi_usage(lang))
    num_s, url = parts[0], parts[1].strip()
    if not _NUM_RE.match(num_s) or not 1 <= int(num_s) <= 999:
        return await reply(screens.error(lang, "addapi_bad_num"))
    num = str(int(num_s))
    try:
        validate_api_url(url)
    except ApiUrlError as e:
        return await reply(screens.addapi_bad_url(lang, e))

    res = await store.add(num, url)
    if res.status == "unchanged":
        return await reply(screens.addapi_unchanged(lang, num))
    if res.status == "exists":                       # never overwrite silently: ask first
        _purge()
        token = secrets.token_hex(4)
        _pending[token] = (message.from_user.id, num, url, time.time() + _PENDING_TTL)
        return await reply(screens.addapi_duplicate(lang, num, token))
    log.info("autolike api %s %s by %s", num, res.status, message.from_user.id)   # no URL
    await reply(screens.addapi_saved(lang, num, url, res.status, res.is_default))


@bot.on_callback_query(filters.regex(rf"^{kb.CB_APICONF}[yn]:[0-9a-f]{{8}}$"))
@safe_handler
async def addapi_confirm_cb(client, cbq: CallbackQuery):
    lang = await user_strings(cbq.from_user.id)
    if cbq.message is None or not is_admin(cbq.from_user.id):
        return await answer(cbq, plain(lang["err_admin_only"]), True)
    _, action, token = cbq.data.split(":")
    _purge()
    item = _pending.get(token)
    if item is None or item[0] != cbq.from_user.id:
        return await answer(cbq, lang["err_expired"], True)
    _pending.pop(token, None)
    await answer(cbq)
    if action == "n":
        return await edit_screen(cbq, *screens.addapi_cancelled(lang))
    _, num, url, _ = item
    res = await store.add(num, url, replace=True)
    log.info("autolike api %s %s by %s", num, res.status, cbq.from_user.id)
    await edit_screen(cbq, *screens.addapi_saved(lang, num, url, res.status, res.is_default))
