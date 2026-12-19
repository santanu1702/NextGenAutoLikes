"""
/broadcast (owner only; works with or without the slash).

  reply to a message + /broadcast            -> copied to everyone (text, photo, video, audio,
                                                gif, sticker, … with their original formatting
                                                and captions)
  reply to a message + /broadcast forward    -> forwarded instead (keeps the "forwarded from")
  /broadcast <text>                          -> formatted text: bold, italic, strikethrough,
                                                spoiler, blockquote, links and emojis are kept
  photo/video/audio/gif + caption starting with /broadcast
                                             -> that media with the rest of the caption

Never flattened to plain text and never round-tripped through HTML: the text goes out
with Telegram's own entity list (re-offset after the command word is removed, in UTF-16
units like Telegram counts them), so characters such as < > & stay literal and every
style survives. Blocked / deleted / never-started users are remembered
(and skipped next time); FloodWait is waited out; one bad user never stops the run.
"""
import asyncio
import copy
import logging
import re
import time

from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait, RPCError
from pyrogram.types import Message

from core.client import bot
from database import db
from utils import screens
from utils.commands import command_any
from utils.decorators import owner_only, safe_handler
from utils.helpers import _UNREACHABLE, classify_telegram_error, edit_screen, send_screen
from utils.language import user_strings

log = logging.getLogger("FFLike.broadcast")

SEND_GAP = 0.05                 # ~20 messages/second, under Telegram's ~30/s broadcast limit
PROGRESS_EVERY = 50
MAX_FLOOD_WAIT = 600
MAX_TEXT = 4096

_running = False
_tasks: set = set()             # strong references so background tasks are not garbage-collected
_CMD_RE = re.compile(r"^\s*/?broadcast(?:@\w+)?(?:\s+|$)", re.I)
_FWD_RE = re.compile(r"^(?:forward|--forward|-f)(?:\s+|$)", re.I)


def _u16(text: str) -> int:
    """Length in UTF-16 code units — the unit Telegram uses for entity offsets."""
    return len(text.encode("utf-16-le")) // 2


def strip_prefix(text: str, entities, pattern) -> tuple[str, list]:
    """Remove a leading match of `pattern` (and trailing whitespace) from text and
    shift/trim the entities to the new text. Entities fully inside the removed part
    (e.g. the bot_command entity) are dropped."""
    entities = list(entities or [])
    m = pattern.match(text)
    cut_chars = m.end() if m else 0
    cut = _u16(text[:cut_chars])
    rest = text[cut_chars:].rstrip()
    new_len = _u16(rest)
    out = []
    for e in entities:
        start, end = max(e.offset, cut) - cut, min(e.offset + e.length - cut, new_len)
        if end <= start:
            continue
        c = copy.copy(e)
        c.offset, c.length = start, end - start
        out.append(c)
    return rest, out


def parse_request(message: Message) -> dict:
    """Work out what to broadcast.
    -> {mode, text, entities, forward, source}; mode: copy | caption | text | forward_no_reply | none"""
    if message.text is not None:
        own, ents = str(message.text), message.entities
    elif message.caption is not None:
        own, ents = str(message.caption), message.caption_entities
    else:
        own, ents = "", []
    text, ents = strip_prefix(own, ents, _CMD_RE)
    forward = False
    if _FWD_RE.match(text):
        forward = True
        text, ents = strip_prefix(text, ents, _FWD_RE)
    base = {"text": text, "entities": ents, "forward": forward, "source": None}
    src = message.reply_to_message
    if src is not None and not getattr(src, "empty", False):
        return {**base, "mode": "copy", "text": "", "entities": [], "source": src}
    if forward:
        return {**base, "mode": "forward_no_reply"}
    if message.text is None and message.caption is not None:          # media + caption
        return {**base, "mode": "caption", "source": message}
    if text.strip():
        return {**base, "mode": "text"}
    return {**base, "mode": "none"}


async def _send_one(client, uid: int, req: dict):
    mode = req["mode"]
    if mode == "copy":
        return await (req["source"].forward(uid) if req["forward"] else req["source"].copy(uid))
    if mode == "caption":
        return await req["source"].copy(uid, caption=req["text"], caption_entities=req["entities"] or None,
                                        parse_mode=ParseMode.DISABLED)
    return await client.send_message(uid, req["text"], entities=req["entities"] or None,
                                     parse_mode=ParseMode.DISABLED)


async def deliver(client, uid: int, req: dict) -> str:
    """-> 'sent' | 'unreachable' | 'failed'. Never raises (except cancellation)."""
    for _ in range(3):
        try:
            await _send_one(client, uid, req)
            return "sent"
        except FloodWait as fw:
            wait = min(int(fw.value), MAX_FLOOD_WAIT) + 1
            log.warning("FloodWait %ss during broadcast — waiting", fw.value)
            await asyncio.sleep(wait)
        except _UNREACHABLE as e:
            await db.mark_unreachable(uid, classify_telegram_error(e))
            return "unreachable"
        except RPCError as e:
            log.warning("broadcast to %s failed: %s", uid, type(e).__name__)
            return "failed"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("broadcast to %s failed unexpectedly: %s", uid, type(e).__name__)
            return "failed"
    return "failed"


async def run_broadcast(client, chat_id: int, lang: dict, req: dict, progress_msg) -> dict:
    global _running
    started = time.time()
    counts = {"sent": 0, "unreachable": 0, "failed": 0}
    try:
        targets = await db.broadcast_targets()
        total = len(targets)
        for i, uid in enumerate(targets, 1):
            counts[await deliver(client, uid, req)] += 1
            if progress_msg is not None and i % PROGRESS_EVERY == 0 and i < total:
                await edit_screen(progress_msg, *screens.broadcast_progress(lang, i, total))
            await asyncio.sleep(SEND_GAP)
        summary = screens.broadcast_summary(lang, total, counts["sent"], counts["unreachable"],
                                            counts["failed"], time.time() - started)
        if progress_msg is not None:
            await edit_screen(progress_msg, *summary)
        else:
            await send_screen(client, chat_id, *summary)
        log.info("broadcast done: total=%d %s", total, counts)
        return {"total": total, **counts}
    finally:
        _running = False


@bot.on_message(command_any("broadcast", allow_caption=True) & ~filters.bot)
@safe_handler
@owner_only
async def broadcast_cmd(client, message: Message):
    global _running
    lang = await user_strings(message.from_user.id)

    async def reply(screen):
        return await send_screen(client, message.chat.id, *screen, reply_to=message.id)

    req = parse_request(message)
    if req["mode"] == "none":
        return await reply(screens.broadcast_usage(lang))
    if req["mode"] == "forward_no_reply":
        return await reply(screens.error(lang, "bc_forward_needs_reply"))
    if req["mode"] == "text" and len(req["text"]) > MAX_TEXT:
        return await reply(screens.error(lang, "bc_too_long", MAX_TEXT))
    if _running:
        return await reply(screens.error(lang, "bc_busy"))
    total = len(await db.broadcast_targets())
    if total == 0:
        return await reply(screens.error(lang, "bc_nobody"))

    _running = True
    progress = await reply(screens.broadcast_progress(lang, 0, total))
    task = asyncio.create_task(run_broadcast(client, message.chat.id, lang, req, progress))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
