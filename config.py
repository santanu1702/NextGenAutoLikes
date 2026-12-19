"""
config.py — every setting lives here, read from environment variables / .env.
Copy .env.sample -> .env and fill in the values.
"""
import os
import sys

from dotenv import load_dotenv

load_dotenv()


# ── helpers ──────────────────────────────────────────────────────────────────
def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip().strip('"').strip("'")




def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default






def _tg_url(name: str, default: str) -> str:
    """Accept '@chat', 'chat', 't.me/chat' or a full link -> valid https URL.
    Telegram rejects a WHOLE message if one button URL is invalid."""
    v = _env(name)
    if not v:
        return default
    if v.startswith(("https://", "http://", "tg://")):
        return v.replace("http://", "https://", 1)
    v = v.replace("t.me/", "").replace("telegram.me/", "").lstrip("@").strip("/")
    return f"https://t.me/{v}" if v else default


def _required(name: str) -> str:
    val = _env(name)
    if not val:
        sys.exit(f"[config] Missing required environment variable: {name}  (see .env.sample)")
    return val


# ── Telegram (required) ──────────────────────────────────────────────────────
API_ID = int(_required("API_ID"))
API_HASH = _required("API_HASH")
BOT_TOKEN = _required("BOT_TOKEN")
OWNER_ID = int(_required("OWNER_ID"))


def _id_list(name: str) -> frozenset:
    out = set()
    for part in _env(name).replace(";", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return frozenset(out)


# Telegram user IDs (numbers, never usernames) allowed to use admin commands.
ADMIN_IDS = _id_list("ADMIN_IDS")
SESSION_NAME = _env("SESSION_NAME", "FreeFireAutolike")

# ── Branding / links ─────────────────────────────────────────────────────────
BOT_NAME = _env("BOT_NAME", "Free Fire Autolike")
SUPPORT_URL = _tg_url("SUPPORT_URL", "https://t.me/TheRealSanatani")
UPDATES_URL = _tg_url("UPDATES_URL", "https://t.me/FreeFireOfficialCommunity")
OWNER_URL = _tg_url("OWNER_URL", "https://t.me/TheRealSanatani")


def _image_list(name: str, default: list) -> list:
    """Comma-separated URLs from the environment, else the default list."""
    raw = _env(name)
    items = [u.strip() for u in raw.split(",")] if raw else list(default)
    return [u for u in items if u.startswith(("http://", "https://"))]


def _image_url(name: str, default: str):
    """Image URL from the environment (or default). 'none' / 'off' / '-' disables it."""
    v = _env(name, default)
    return v if v.startswith(("http://", "https://")) else None


# Start / help screens pick one of these at random (a single entry is fine).
START_PHOTOS = _image_list("START_PHOTOS", [
    "https://files.catbox.moe/jgt2vm.png",
])
# /ping has its own image. Set PING_IMG_URL=none to disable it.
PING_IMG_URL = _image_url("PING_IMG_URL", "https://files.catbox.moe/ddzvc0.jpg")

# ── Language ─────────────────────────────────────────────────────────────────
DEFAULT_LANG = "en"

# ── Storage ──────────────────────────────────────────────────────────────────
DB_PATH = _env("DB_PATH", "data/bot.db")

# ── Autolike APIs ────────────────────────────────────────────────────────────
# API URLs / the default API are NOT configured here: admins add them with
# /addautolikeapi and they are stored in the database (see core/api_store.py).

# Regions offered to users (comma separated).
REGIONS = [
    r.strip().upper()
    for r in _env("REGIONS", "IND,BD,SG,ID,BR,ME,NA,SAC,TH,VN,PK,TW,CIS,EU,US").split(",")
    if r.strip()
]

# ── Bot-side limits (internal constants, not environment settings) ───────────
COOLDOWN_SECONDS = 30      # between two like requests of one user (owner exempt)
DAILY_LIMIT = 5            # successful likes per user per UTC day (owner exempt)
UID_MIN_LEN = 6
UID_MAX_LEN = 12

# ── Daily autolike schedule (internal constants) ─────────────────────────────
AUTOLIKE_TIME = "04:00"            # every day at 04:00 IST (Asia/Kolkata, UTC+05:30, no DST)
AUTOLIKE_MAX_TARGET = 100000
AUTOLIKE_RETRY_DELAYS = (300, 900, 1800)   # seconds before retry 2, 3, 4 after an API error
AUTOLIKE_POLL_SECONDS = 30
AUTOLIKE_JOB_GAP = 2.0             # pause between two UIDs in one run

# ── Runtime ──────────────────────────────────────────────────────────────────
PORT = _env_int("PORT", 0)                              # >0 starts a /health endpoint
LOG_LEVEL = _env("LOG_LEVEL", "INFO").upper()
