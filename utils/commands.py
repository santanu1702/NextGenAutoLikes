"""
Command filter that accepts BOTH `/name args` and `name args` (no slash), plus
`/name@BotUsername` (and, with allow_caption=True, the same inside a media caption). noslash_private_only=True accepts the no-slash form only in private chats. Sets message.command (like pyrogram's filters.command) and
message.cmd_rest (the untouched text after the command word, so URLs containing
`&`, `=` or quotes are never split or reinterpreted).
"""
from pyrogram import filters
from pyrogram.enums import ChatType


def command_any(*names: str, allow_caption: bool = False, noslash_private_only: bool = False):
    wanted = {n.lower() for n in names}

    async def func(flt, client, message):
        text = getattr(message, "text", None)
        if not text and allow_caption:
            text = getattr(message, "caption", None)           # photo/video/audio/gif + caption
        if not text or not message.from_user:
            return False
        parts = text.strip().split(None, 1)
        if not parts:
            return False
        if noslash_private_only and not text.lstrip().startswith("/"):
            # the plain word (e.g. "start") only counts in a private chat, never in group talk
            if getattr(getattr(message, "chat", None), "type", None) != ChatType.PRIVATE:
                return False
        word = parts[0].lstrip("/").lower()
        if "@" in word:
            word, _, target = word.partition("@")
            me = getattr(client, "me", None)
            if me and me.username and target != me.username.lower():
                return False
        if word not in wanted:
            return False
        rest = parts[1] if len(parts) > 1 else ""
        message.command = [word] + rest.split()
        message.cmd_rest = rest.strip()
        return True

    return filters.create(func, "command_any_" + "_".join(sorted(wanted)))
