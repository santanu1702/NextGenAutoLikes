"""Telegram-safe send / edit helpers with FloodWait handling and honest logging."""
import asyncio
import logging
import random
import time
from typing import Optional

from pyrogram.errors import (
    FloodWait, Forbidden, InputUserDeactivated, MessageNotModified, PeerIdInvalid,
    UserDeactivated, UserDeactivatedBan, UserIsBlocked,
)
from pyrogram.types import ReplyParameters
from nextgram import rich_edit, rich_img, rich_send
from nextgram.rich_ui import _input_rich

import config

log = logging.getLogger("FFLike.helpers")
MAX_FLOOD_SLEEP = 60


_bad_images: dict[str, float] = {}          # url -> time until which we skip it
_BAD_IMAGE_TTL = 600


def _remember_bad(photo: Optional[str]) -> None:
    if photo:
        _bad_images[photo] = time.time() + _BAD_IMAGE_TTL
        log.warning("image rejected by Telegram, skipping it for %ds", _BAD_IMAGE_TTL)


def _usable(url: Optional[str]) -> bool:
    return bool(url) and _bad_images.get(url, 0) < time.time()


def start_photo() -> Optional[str]:
    """One of config.START_PHOTOS (random), skipping images Telegram recently rejected."""
    ok = [u for u in config.START_PHOTOS if _usable(u)]
    return random.choice(ok) if ok else None


def ping_photo() -> Optional[str]:
    return config.PING_IMG_URL if _usable(config.PING_IMG_URL) else None


def _variants(body: str, kb: str, photo: Optional[str]) -> list[tuple[str, str]]:
    out = []
    if photo:
        out.append(("full", rich_img(photo) + body + kb))
    out.append(("no-image", body + kb))
    out.append(("no-buttons", body))
    return out


async def _flood_retry(coro_factory, tries: int = 2):
    for attempt in range(tries):
        try:
            return await coro_factory()
        except FloodWait as fw:
            if attempt == tries - 1 or fw.value > MAX_FLOOD_SLEEP:
                raise
            log.warning("FloodWait %ss — sleeping", fw.value)
            await asyncio.sleep(fw.value + 1)


async def send_screen(client, chat_id: int, body: str, kb: str = "",
                      photo: Optional[str] = None, reply_to: Optional[int] = None):
    """Send a rich message; degrade gracefully (drop image -> drop buttons ->
    nextgram plain text) and log the REAL Telegram error each time."""
    extra = {"reply_parameters": ReplyParameters(message_id=reply_to)} if reply_to else {}
    variants = _variants(body, kb, photo)
    for i, (label, html) in enumerate(variants):
        try:
            msg = await _flood_retry(lambda: client.send_rich_message(
                chat_id=chat_id, rich_message=_input_rich(html), **extra))
            if i:
                log.warning("rich message sent as '%s' (richer version failed)", label)
                if photo and label != "full":
                    _remember_bad(photo)
            return msg
        except Exception as e:
            log.error("rich send '%s' failed: %s: %s", label, type(e).__name__, e)
    try:
        return await rich_send(client, chat_id, body + kb, reply_to_message_id=reply_to)
    except Exception:
        log.exception("all send fallbacks failed")
        return None


async def edit_screen(target, body: str, kb: str = "", photo: Optional[str] = None) -> bool:
    """Edit a message (Message or CallbackQuery) in place. Returns True if the
    screen is now showing (or already showed) the requested content."""
    msg = getattr(target, "message", None) or target
    client = getattr(target, "_client", None) or getattr(msg, "_client", None)
    for i, (label, html) in enumerate(_variants(body, kb, photo)):
        try:
            await _flood_retry(lambda: client.edit_message_text(
                chat_id=msg.chat.id, message_id=msg.id, rich_message=_input_rich(html)))
            if i and photo and label != "full":
                _remember_bad(photo)
            return True
        except MessageNotModified:
            return True
        except Exception as e:
            log.error("rich edit '%s' failed: %s: %s", label, type(e).__name__, e)
    # last resort: nextgram's own edit (plain), then a brand-new message
    try:
        await rich_edit(target, body + kb)
        return True
    except Exception:
        pass
    try:
        await send_screen(client, msg.chat.id, body, kb, photo)
        return True
    except Exception:
        return False


async def answer(cbq, text: str = "", alert: bool = False) -> None:
    try:
        await cbq.answer(text, show_alert=alert)
    except Exception:
        pass     # expired / already answered


# ── proactive messages to a user (autolike notifications) ────────────────────
def classify_telegram_error(exc: BaseException) -> str:
    """-> blocked | not_started | deactivated | other  (selects a translated reason)"""
    if isinstance(exc, UserIsBlocked):
        return "blocked"
    if isinstance(exc, (InputUserDeactivated, UserDeactivated, UserDeactivatedBan)):
        return "deactivated"
    if isinstance(exc, PeerIdInvalid):
        return "not_started"          # the bot has never talked to this id
    if isinstance(exc, Forbidden):
        return "blocked"
    return "other"


_UNREACHABLE = (UserIsBlocked, InputUserDeactivated, UserDeactivated, UserDeactivatedBan, PeerIdInvalid, Forbidden)


async def notify_user(client, user_id: int, body: str, kb: str = "") -> tuple[bool, Optional[str]]:
    """Send a rich message to a user. Never raises.
    -> (True, None) or (False, reason) with reason from classify_telegram_error()."""
    try:
        await _flood_retry(lambda: client.send_rich_message(chat_id=user_id, rich_message=_input_rich(body + kb)))
        return True, None
    except _UNREACHABLE as e:
        return False, classify_telegram_error(e)
    except Exception as e:
        log.warning("rich notification to %s failed (%s); trying plain text", user_id, type(e).__name__)
    try:
        from nextgram import rich_to_plain          # tags -> readable text
        await _flood_retry(lambda: client.send_message(user_id, rich_to_plain(body), parse_mode=None))
        return True, None
    except _UNREACHABLE as e:
        return False, classify_telegram_error(e)
    except Exception as e:
        log.warning("plain notification to %s failed (%s)", user_id, type(e).__name__)
        return False, "other"
