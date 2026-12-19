import logging

from pyrogram import filters
from pyrogram.types import CallbackQuery, Message

from core.api_store import store
from core.client import bot
from database import db
from utils import buttons as kb, screens
from utils.commands import command_any
from utils.decorators import owner_only, safe_handler
from utils.formatters import plain
from utils.helpers import answer, edit_screen, send_screen
from utils.language import user_strings
from utils.permissions import is_owner

log = logging.getLogger("FFLike.owner")


@bot.on_message(filters.command("stats") & ~filters.bot)
@safe_handler
@owner_only
async def stats_cmd(client, message: Message):
    lang = await user_strings(message.from_user.id)
    await send_screen(client, message.chat.id, *screens.stats(lang, await db.stats()), reply_to=message.id)


# ── /autolikeapilist — owner only; the only place full API URLs are displayed ─
async def _apilist_screen(lang: dict):
    return screens.apilist(lang, await store.list_apis(), await store.default_num())


@bot.on_message(command_any("autolikeapilist") & ~filters.bot)
@safe_handler
@owner_only
async def apilist_cmd(client, message: Message):
    lang = await user_strings(message.from_user.id)
    await send_screen(client, message.chat.id, *await _apilist_screen(lang), reply_to=message.id)


@bot.on_callback_query(filters.regex(rf"^{kb.CB_APIDEF}\d{{1,3}}$"))
@safe_handler
async def set_default_cb(client, cbq: CallbackQuery):
    lang = await user_strings(cbq.from_user.id)
    if not is_owner(cbq.from_user.id):
        return await answer(cbq, plain(lang["err_owner_only"]), True)
    if cbq.message is None:
        return await answer(cbq, lang["err_expired"], True)
    num = cbq.data[len(kb.CB_APIDEF):]
    status = await store.set_default(num)
    if status in ("missing", "disabled"):
        return await answer(cbq, lang["apl_default_bad"], True)
    await answer(cbq, lang["apl_default_same"] if status == "same" else lang["apl_default_set"].format(num))
    await edit_screen(cbq, *await _apilist_screen(lang))
