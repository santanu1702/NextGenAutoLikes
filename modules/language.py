from pyrogram import filters
from pyrogram.types import CallbackQuery, Message

from core.client import bot
from database import db
from strings import get_string, languages_present
from utils import buttons as kb, screens
from utils.decorators import safe_handler
from utils.helpers import answer, edit_screen, send_screen
from utils.language import user_strings


@bot.on_message(filters.command(["language", "lang", "setlang"]) & ~filters.bot)
@safe_handler
async def language_cmd(client, message: Message):
    user = message.from_user
    if not user:
        return
    lang = await user_strings(user.id)
    body, keyboard = screens.language_menu(lang, await db.get_lang(user.id), "h")
    await send_screen(client, message.chat.id, body, keyboard)


@bot.on_callback_query(filters.regex(f"^{kb.CB_LANG}[hp]$"))
@safe_handler
async def show_language_cb(client, cbq: CallbackQuery):
    lang = await user_strings(cbq.from_user.id)
    if cbq.message is None:
        return await answer(cbq, lang["err_expired"], True)
    await answer(cbq)
    origin = cbq.data[len(kb.CB_LANG):]
    body, keyboard = screens.language_menu(lang, await db.get_lang(cbq.from_user.id), origin)
    await edit_screen(cbq, body, keyboard)


@bot.on_callback_query(filters.regex(f"^{kb.CB_SETLANG}[a-z]+:[hp]$"))
@safe_handler
async def set_language_cb(client, cbq: CallbackQuery):
    uid = cbq.from_user.id
    lang = await user_strings(uid)
    if cbq.message is None:
        return await answer(cbq, lang["err_expired"], True)
    code, origin = cbq.data[len(kb.CB_SETLANG):].split(":")
    if code not in languages_present:
        return await answer(cbq, lang["lang_invalid"], True)
    if code == await db.get_lang(uid):
        return await answer(cbq, lang["lang_same"])
    await db.set_lang(uid, code)
    new = get_string(code)                       # everything below is in the NEW language
    await answer(cbq, new["lang_changed"])
    body, keyboard = screens.language_menu(new, code, origin)
    await edit_screen(cbq, body, keyboard)
