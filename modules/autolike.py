"""/autolike <region> <uid> <target_likes> [user_id] — owner only, with or without the slash."""
import logging
import re

from pyrogram import filters
from pyrogram.types import Message

import config
from core.autolike_store import store
from core.client import bot
from database import db
from strings import get_string
from utils import screens
from utils.commands import command_any
from utils.decorators import owner_only, safe_handler
from utils.formatters import esc
from utils.helpers import notify_user, send_screen
from utils.language import user_strings
from utils.timeutils import now_ist

log = logging.getLogger("FFLike.autolike")
_UID_RE = re.compile(rf"^\d{{{config.UID_MIN_LEN},{config.UID_MAX_LEN}}}$")
_TARGET_RE = re.compile(r"^\d{1,7}$")
_USER_ID_RE = re.compile(r"^\d{5,15}$")


@bot.on_message(command_any("autolike") & ~filters.bot)
@safe_handler
@owner_only
async def autolike_cmd(client, message: Message):
    owner = message.from_user
    lang = await user_strings(owner.id)

    async def reply(screen):
        return await send_screen(client, message.chat.id, *screen, reply_to=message.id)

    args = message.command[1:]
    if len(args) not in (3, 4):
        return await reply(screens.autolike_usage(lang))
    region, uid, target_s = args[0].upper(), args[1], args[2]
    if region not in config.REGIONS:
        return await reply(screens.error(lang, "like_bad_region", esc(region)[:20]))
    if not _UID_RE.match(uid):
        return await reply(screens.error(lang, "like_bad_uid", config.UID_MIN_LEN, config.UID_MAX_LEN))
    if not _TARGET_RE.match(target_s) or not 1 <= int(target_s) <= config.AUTOLIKE_MAX_TARGET:
        return await reply(screens.error(lang, "al_bad_target", config.AUTOLIKE_MAX_TARGET))

    assigned, bad_user = None, None
    if len(args) == 4:
        if _USER_ID_RE.match(args[3]):
            assigned = int(args[3])
        else:
            bad_user = args[3]                      # saved WITHOUT an assignment, and the owner is told why

    result = await store.add(uid, region, int(target_s), assigned, owner.first_name or str(owner.id), owner.id, now_ist())
    job = result.job
    log.info("autolike %s uid=%s region=%s target=%s assigned=%s by=%s",
             "added" if result.created else "updated", uid, region, job["target"], job.get("assigned_to"), owner.id)

    # tell the assigned user right away; a failure never cancels the autolike
    notes = ""
    target_user = job.get("assigned_to") if assigned is not None else None
    if bad_user is not None:
        notes = screens.autolike_notice(lang, False, invalid_id=bad_user)
    elif target_user:
        user_lang = get_string(await db.get_lang(target_user))
        ok, reason = await notify_user(client, target_user, screens.autolike_notify_assigned(user_lang, job))
        await store.set_notify_result(uid, ok, reason)
        notes = screens.autolike_notice(lang, ok, reason)
        if not ok:
            log.warning("could not notify user %s about new autolike: %s", target_user, reason)
    await reply(screens.autolike_saved(lang, job, result.created, notes))
