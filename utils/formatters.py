"""Text helpers: Unicode small-caps, escaping, durations, safe truncation."""
import re
from typing import Any

from nextgram import rich_esc

# ── small caps ───────────────────────────────────────────────────────────────
_SC = dict(zip(
    "abcdefghijklmnopqrstuvwxyz",
    "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ",
))
_SC.update({k.upper(): v for k, v in list(_SC.items())})

# tags | entities | {placeholders} | urls  -> never touched
_TOKEN = re.compile(r"(<[^>]+>|&[a-zA-Z0-9#]+;|\{[^}]*\}|https?://\S+)")
_CODE_OPEN = re.compile(r"^<(code|pre)\b", re.I)
_CODE_CLOSE = re.compile(r"^</(code|pre)\s*>", re.I)


def small_caps(text: str) -> str:
    """Convert visible text to small caps, leaving HTML tags, entities,
    {format placeholders}, URLs and anything inside <code>/<pre> untouched."""
    out, depth = [], 0
    for part in _TOKEN.split(text):
        if not part:
            continue
        if _TOKEN.fullmatch(part):
            if _CODE_OPEN.match(part):
                depth += 1
            elif _CODE_CLOSE.match(part):
                depth = max(0, depth - 1)
            out.append(part)
        elif depth:
            out.append(part)
        else:
            out.append("".join(_SC.get(c, c) for c in part))
    return "".join(out)


# ── misc ─────────────────────────────────────────────────────────────────────
def esc(value: Any) -> str:
    return rich_esc("" if value is None else str(value))


def code(value: Any) -> str:
    return f"<code>{esc(value)}</code>"






def human_duration(seconds: float) -> str:
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = [f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m" if m else "", f"{s}s"]
    return " ".join(p for p in parts if p)


def fmt_int(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "—"


SEP = "━━━━━━━━━━━━━━━━━━━━"


def sep() -> str:
    """The one separator used by every new screen."""
    return f"<p>{SEP}</p>"


def plain(text: str) -> str:
    """Strip tags/entities -> text safe for callback toasts."""
    import html as _html
    return _html.unescape(re.sub(r"<[^>]+>", "", text))
