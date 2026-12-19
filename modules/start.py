from pyrogram import filters
from pyrogram.types import CallbackQuery, Message

from core.client import bot
from database import db
from nextgram import sanitize_display_name
from utils import buttons as kb, screens
from utils.commands import command_any
from utils.decorators import safe_handler
from utils.helpers import answer, edit_screen, start_photo, send_screen
from utils.language import user_strings


# "/start" anywhere; plain "start" only in private chats (so a group chatting about
# "start" does not trigger the bot)
@bot.on_message(command_any("start", noslash_private_only=True) & ~filters.bot)
@safe_handler
async def start_cmd(client, message: Message):
    user = message.from_user
    if not user:
        return
    await db.touch_user(user.id, user.first_name, user.username or "")
    lang = await user_strings(user.id)
    body, keyboard = screens.welcome(lang, user.id, sanitize_display_name(user.first_name))
    await send_screen(client, message.chat.id, body, keyboard, start_photo())


@bot.on_callback_query(filters.regex(f"^{kb.CB_HOME}$"))
@safe_handler
async def home_cb(client, cbq: CallbackQuery):
    if cbq.message is None:
        return await answer(cbq, (await user_strings(cbq.from_user.id))["err_expired"], True)
    await answer(cbq)
    lang = await user_strings(cbq.from_user.id)
    body, keyboard = screens.welcome(lang, cbq.from_user.id, sanitize_display_name(cbq.from_user.first_name))
    await edit_screen(cbq, body, keyboard, start_photo())
