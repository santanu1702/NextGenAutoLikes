"""Handler decorators: error shield + owner gate."""
import functools
import logging

from pyrogram.errors import FloodWait
import asyncio

from utils.helpers import answer, send_screen
from utils.language import user_strings
from utils.permissions import is_admin, is_owner
from nextgram import rich_heading, rich_note

log = logging.getLogger("FFLike.handlers")


def _err_body(lang: dict) -> str:
    return rich_heading(lang["err_title"], level=3) + rich_note(lang["err_generic"])


def safe_handler(fn):
    """Never let an exception escape a handler: log it, tell the user kindly."""
    @functools.wraps(fn)
    async def wrapper(client, update, *a, **kw):
        try:
            return await fn(client, update, *a, **kw)
        except FloodWait as fw:
            log.warning("FloodWait %ss in %s", fw.value, fn.__name__)
            await asyncio.sleep(min(fw.value, 30))
        except Exception:
            log.exception("Unhandled error in %s", fn.__name__)
            user = getattr(update, "from_user", None)
            lang = await user_strings(user.id if user else None)
            try:
                if hasattr(update, "data"):            # CallbackQuery
                    await answer(update, lang["err_toast"], True)
                else:
                    await send_screen(client, update.chat.id, _err_body(lang), reply_to=update.id)
            except Exception:
                pass
    return wrapper


def owner_only(fn):
    @functools.wraps(fn)
    async def wrapper(client, message, *a, **kw):
        if not is_owner(message.from_user.id if message.from_user else None):
            lang = await user_strings(message.from_user.id if message.from_user else None)
            await send_screen(client, message.chat.id,
                              rich_heading(lang["err_title"], level=3) + rich_note(lang["err_owner_only"]),
                              reply_to=message.id)
            return
        return await fn(client, message, *a, **kw)
    return wrapper


def admin_only(fn):
    """Owner or ADMIN_IDS. Everyone else gets a plain refusal."""
    @functools.wraps(fn)
    async def wrapper(client, message, *a, **kw):
        uid = message.from_user.id if message.from_user else None
        if not is_admin(uid):
            lang = await user_strings(uid)
            await send_screen(client, message.chat.id,
                              rich_heading(lang["err_title"], level=3) + rich_note(lang["err_admin_only"]),
                              reply_to=message.id)
            return
        return await fn(client, message, *a, **kw)
    return wrapper
