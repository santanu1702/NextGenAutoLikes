"""Generic callbacks: close / noop, plus a graceful answer for expired or
unknown buttons (anything not owned by another module)."""
from pyrogram import filters
from pyrogram.types import CallbackQuery

from core.client import bot
from utils import buttons as kb
from utils.decorators import safe_handler
from utils.helpers import answer
from utils.language import user_strings


@bot.on_callback_query(filters.regex(f"^{kb.CB_CLOSE}$"))
@safe_handler
async def close_cb(client, cbq: CallbackQuery):
    await answer(cbq)
    try:
        if cbq.message:
            await cbq.message.delete()
    except Exception:
        pass


@bot.on_callback_query(filters.regex(f"^{kb.CB_NOOP}$"))
async def noop_cb(client, cbq: CallbackQuery):
    await answer(cbq)


async def _unknown(_, __, cbq: CallbackQuery) -> bool:
    return not kb.is_known_callback(cbq.data)


@bot.on_callback_query(filters.create(_unknown))
@safe_handler
async def unknown_cb(client, cbq: CallbackQuery):
    lang = await user_strings(cbq.from_user.id if cbq.from_user else None)
    await answer(cbq, lang["err_expired"], True)
