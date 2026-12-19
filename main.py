"""Application entry point."""
import asyncio
import importlib
import re
import sys

from pyrogram import idle
from pyrogram.errors import FloodWait
from pyrogram.types import BotCommand

from utils.logs import setup_logging

LOGGER = setup_logging()

from core import health, like_api
from core.scheduler import Scheduler               # noqa: E402
from core.api_store import store                    # noqa: E402
from core.client import bot                            # noqa: E402
from database import db                                # noqa: E402
from modules import ALL_MODULES                        # noqa: E402
from utils.formatters import small_caps                # noqa: E402

COMMANDS = [
    ("start", "start the bot"),
    ("help", "help & commands"),
    ("regions", "list supported regions"),
    ("language", "change language"),
    ("ping", "bot status"),
]


async def start_bot() -> None:
    for attempt in range(10):
        try:
            await bot.start()
            return
        except FloodWait as fw:
            wait = min(fw.value + 5, 1800)
            LOGGER.warning("FloodWait on start — sleeping %ss (attempt %d/10)", wait, attempt + 1)
            await asyncio.sleep(wait)
        except Exception as e:
            m = re.search(r"FLOOD_WAIT.*?(\d+)", str(e))
            if m:
                await asyncio.sleep(min(int(m.group(1)) + 5, 1800))
                continue
            raise
    raise RuntimeError("bot failed to start after 10 attempts")


_scheduler = None


async def shutdown() -> None:
    LOGGER.info("Shutting down…")
    steps = [like_api.close, health.stop, db.close]
    if _scheduler is not None:
        steps.insert(0, _scheduler.stop)
    if bot.is_connected:
        steps.insert(0, bot.stop)
    for step in steps:
        try:
            await step()
        except Exception:
            LOGGER.exception("Error while shutting down (%s)", getattr(step, "__name__", step))
    LOGGER.info("Stopped.")


async def main() -> None:
    await db.connect()
    try:
        for mod in ALL_MODULES:
            try:
                importlib.import_module(f"modules.{mod}")
                LOGGER.info("Loaded module: %s", mod)
            except Exception:
                LOGGER.exception("Failed to load module %s", mod)
        if await store.get_default() is None:
            LOGGER.warning("No default autolike API yet — an admin must run /addautolikeapi.")

        await health.start()
        await start_bot()
        me = await bot.get_me()
        LOGGER.info("Bot started: @%s", me.username)
        global _scheduler
        _scheduler = Scheduler(bot)
        await _scheduler.start()
        try:
            await bot.set_bot_commands([BotCommand(c, f"➻ {small_caps(d)}") for c, d in COMMANDS])
        except Exception as e:
            LOGGER.warning("Could not set bot commands: %s", e)
        await idle()                        # returns on SIGINT / SIGTERM
    finally:
        await shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except Exception:
        LOGGER.exception("Fatal error")
        sys.exit(1)
