import time

from pyrogram import filters
from pyrogram.types import Message

from core.api_store import store
from core.client import START_TIME, bot
from utils import screens
from utils.decorators import safe_handler
from utils.helpers import edit_screen, ping_photo, send_screen
from utils.language import user_strings


@bot.on_message(filters.command("ping") & ~filters.bot)
@safe_handler
async def ping_cmd(client, message: Message):
    """Ping with its own image (PING_IMG_URL); falls back to text if the image fails."""
    lang = await user_strings(message.from_user.id if message.from_user else None)
    configured = await store.get_default() is not None
    photo = ping_photo()
    t0 = time.perf_counter()
    sent = await send_screen(client, message.chat.id,
                             *screens.ping(lang, 0, time.time() - START_TIME, configured),
                             photo=photo, reply_to=message.id)
    latency = (time.perf_counter() - t0) * 1000
    if sent is not None:
        await edit_screen(sent, *screens.ping(lang, latency, time.time() - START_TIME, configured), photo=photo)


@bot.on_message(filters.command("regions") & ~filters.bot)
@safe_handler
async def regions_cmd(client, message: Message):
    lang = await user_strings(message.from_user.id if message.from_user else None)
    await send_screen(client, message.chat.id, *screens.regions(lang), reply_to=message.id)
