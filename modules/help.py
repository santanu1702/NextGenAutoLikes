from pyrogram import filters
from pyrogram.types import CallbackQuery, Message

from core.client import bot
from nextgram import sanitize_display_name
from utils import buttons as kb, screens
from utils.decorators import safe_handler
from utils.helpers import answer, edit_screen, start_photo, send_screen
from utils.formatters import plain
from utils.language import user_strings
from utils.permissions import is_admin, is_owner


@bot.on_message(filters.command("help") & ~filters.bot)
@safe_handler
async def help_cmd(client, message: Message):
    user = message.from_user
    if not user:
        return
    lang = await user_strings(user.id)
    body, keyboard = screens.help_menu(lang, user.id, sanitize_display_name(user.first_name),
                                         is_admin(user.id), is_owner(user.id))
    await send_screen(client, message.chat.id, body, keyboard, start_photo())


@bot.on_callback_query(filters.regex(f"^{kb.CB_HELP}$"))
@safe_handler
async def help_cb(client, cbq: CallbackQuery):
    lang = await user_strings(cbq.from_user.id)
    if cbq.message is None:
        return await answer(cbq, lang["err_expired"], True)
    await answer(cbq)
    body, keyboard = screens.help_menu(lang, cbq.from_user.id, sanitize_display_name(cbq.from_user.first_name),
                                         is_admin(cbq.from_user.id), is_owner(cbq.from_user.id))
    await edit_screen(cbq, body, keyboard, start_photo())


@bot.on_callback_query(filters.regex(f"^{kb.CB_HELPCAT}"))
@safe_handler
async def help_category_cb(client, cbq: CallbackQuery):
    lang = await user_strings(cbq.from_user.id)
    cat = cbq.data[len(kb.CB_HELPCAT):]
    uid = cbq.from_user.id
    if (cat == "owner" and not is_owner(uid)) or (cat == "admin" and not is_admin(uid)):
        return await answer(cbq, plain(lang["err_owner_only" if cat == "owner" else "err_admin_only"]), True)
    screen = screens.help_category(lang, cat) if cat in kb.HELP_CATEGORIES else None
    if cbq.message is None or screen is None:
        return await answer(cbq, lang["err_expired"], True)
    await answer(cbq)
    await edit_screen(cbq, *screen, start_photo())
