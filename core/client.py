"""The single Telegram client instance shared by every module."""
import time

from pyrogram import Client
from pyrogram.enums import ParseMode

import config

bot = Client(
    config.SESSION_NAME,
    api_id=config.API_ID,
    api_hash=config.API_HASH,
    bot_token=config.BOT_TOKEN,
    parse_mode=ParseMode.HTML,
    in_memory=True,
)
START_TIME = time.time()
