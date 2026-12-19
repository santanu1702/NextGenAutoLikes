# Free Fire Autolike Bot

Telegram bot that sends Free Fire likes through **Autolike APIs you add from inside Telegram**, either
manually (`/likeff`) or automatically **every day at 04:00 AM IST** (`/autolike`).
Kurigram + Nextgram rich messages in the style of the *ShizuMusic-Bad* reference: small-caps typography,
in-place inline menus, YAML languages. The interface uses **no emoji** — only the symbols ➥ ➻ ๏ » ➲, bold headings,
`◁` for back and `• HOME •` for home.

> **Honest status.** 150+ automated tests run offline against a local mock provider and a fake Telegram layer.
> Not testable here: the real Telegram connection and how rich messages and the two images render, any real Free Fire
> like API, and Docker / Render / Railway builds. Try `/start`, `/ping`, `/likeff` and one `/autolike` on your own bot first.

## Commands (slash optional for the ones marked *)

| Command | Who | What |
|---|---|---|
| `/start`, `start` | everyone | welcome screen with the start photo (plain `start` works in private chats only) |
| `/help`, `/language`, `/ping`, `/regions` | everyone | help menu, language picker, ping (with its own image), supported regions |
| `/likeff <region> <uid>` * | owner + admins | one manual like through the default API |
| `/addautolikeapi <num> <api_url>` * | owner + admins | add an API (asks before replacing a number) |
| `/autolike <region> <uid> <target_likes> [user_id]` * | **owner** | add a daily autolike |
| `/autolikeapilist` * | **owner** | list APIs with full URLs; buttons pick the default |
| `/broadcast` * | **owner** | message every user (see below) |
| `/stats` | owner | users and manual-like statistics |

The old public `/like` command and everything that belonged only to it are gone. **Admins** are the owner plus the numeric IDs in
`ADMIN_IDS` (never usernames). Help shows the Admin / Owner categories only to people who may use them.

## Autolike APIs
```
/addautolikeapi 1 https://your-app.vercel.app/like?uid={uid}&region={region}
/addautolikeapi 2 https://your-app.vercel.app/like?uid={uid}&server_name={server}&key=SECRET
```
`{uid}`, `{region}`, `{server}` (`{server}` = `{region}` = the region, upper-cased) are replaced everywhere they appear; the rest of the
URL (keys, other parameters) is kept exactly as stored and nothing is ever appended. The first API added is the default; the owner can
switch it from the buttons under `/autolikeapilist`. Only the default API is ever called. URLs/keys appear only in the owner's list and
are never logged. Validation: http/https, no spaces/credentials/unknown placeholders, no localhost/private hosts.

**API reply.** Required: `LikesGivenByAPI`, `LikesbeforeCommand`, `LikesafterCommand` (numbers — **`0` is a valid value**).
`PlayerNickname`, `Level`, `Region`, `UID` are shown when present (`—` otherwise). Keys are matched case-/underscore-insensitively;
a list root or a nested `data`/`result` object is understood. Empty replies, invalid JSON, non-objects, missing counters and HTTP errors each produce
a specific, translated error — never a crash, never an invented result. `LikesGivenByAPI > 0` = success, `0` = **failed**.
Whole body is read before parsing (a reply that arrived in several network chunks used to be cut off and reported as "unreadable").
Logs carry only status, content type, size and top-level key names; API keys are redacted.

## Daily autolike
`/autolike ind 1234567890 100 123456789` (or `autolike ind 1234567890 100`) stores UID, region, target likes, the optional assigned user,
the owner's first name and a running **UID position**. It runs every day at **04:00 IST** (UTC+05:30; internal constant
`AUTOLIKE_TIME`). An autolike added after 04:00 starts the next day. The same UID sent again updates the entry (position and history kept).

* **One API call per UID per day.** Status: `success` (likes given ≥ target), `partial` (some), `failed` (API gave 0 — final for the day, not retried).
* **No duplicates:** a UID that finished today is skipped, across restarts and overlapping passes; a claimed attempt holds a 10-minute lease.
* **API errors** are retried after 5, 15 and 30 minutes (4 attempts a day), then the day is marked `error`; the next day starts fresh.
* **Restarts:** all state is in the database. If the bot was down at 04:00 it catches up the same day, once.
* **Non-blocking:** one asyncio task; every request is awaited, so Telegram handling continues during slow APIs.
* **History:** last 30 runs per UID (time, attempt, status, likes before/after/given).
* **Notifications:** the assigned user is told when the autolike is added and after each `success`/`partial` delivery (in their language).
  If the user cannot be reached (never started the bot, blocked it, deleted account, or the ID is malformed) the owner sees the reason
  and the autolike is **kept**; delivery notification failures are recorded and never undo a delivery.
* Not included: commands to list or remove autolikes (re-adding a UID edits it). Remove an entry by editing the `autolike_jobs` document.

## Broadcast (`/broadcast`, owner only)
* **Reply** to any message with `/broadcast` → it is *copied* to everyone: text, photo, video, audio, GIF, sticker, voice, documents… with
  their formatting and captions. `/broadcast forward` (or `-f`) *forwards* instead.
* `/broadcast your text` → bold, italic, underline, strikethrough, spoiler, blockquote, links, code and emoji are kept.
* Send a photo/video/audio/GIF with `/broadcast` at the start of its caption → that media with the rest of the caption.
* Formatting travels as Telegram's own entity list (UTF-16 offsets recalculated after the command word is removed), never through HTML, so
  `<`, `>` and `&` in your text stay literal.
* Goes to every known user except those a previous broadcast found unreachable (blocked / deleted / never started); they are remembered
  and cleared automatically when they message the bot again. FloodWait is waited out, other errors only count as "failed", live progress and a
  final summary (recipients, delivered, unreachable, failed, time) are shown. One broadcast at a time.

## Images
`START_PHOTOS` (default `https://files.catbox.moe/jgt2vm.png`) is used by `/start`, Home and Help; `PING_IMG_URL`
(default `https://files.catbox.moe/ddzvc0.jpg`) by `/ping`. Set them in `.env` or `config.py`; `PING_IMG_URL=none` disables the ping image.
If Telegram rejects an image the message is sent without it (buttons intact) and that image is skipped for 10 minutes.

## Storage
SQLite (`DB_PATH`). APIs live in one JSON document (`settings` / `autolike_config`), autolikes in another (`autolike_jobs`); there is no
MongoDB. Additive tables only: `settings`, `unreachable`. Writes are serialised, unknown keys are preserved, and a corrupt document is
backed up to `<key>.corrupt.<timestamp>` before anything is rewritten.

## Setup
```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.sample .env        # API_ID, API_HASH, BOT_TOKEN, OWNER_ID (+ ADMIN_IDS)
python main.py
```
Then: `/addautolikeapi 1 <url>` → `/likeff ind <uid>` → `/autolike ind <uid> 100 <user_id>`.

**Settings (`.env`):** required `API_ID`, `API_HASH`, `BOT_TOKEN`, `OWNER_ID`; optional `ADMIN_IDS`, `BOT_NAME`, `SUPPORT_URL`, `UPDATES_URL`,
`OWNER_URL`, `START_PHOTOS`, `PING_IMG_URL`, `DB_PATH`, `REGIONS`, `PORT`, `LOG_LEVEL`. Premium-emoji and Like-API settings no longer exist.
Admin limits (30 s cooldown, 5 successful `/likeff` per UTC day) are constants in `config.py`; the owner is exempt.

## Deployment
Keep `DB_PATH` on a **persistent disk/volume** — APIs, autolikes, history and languages live there.
* **Render + UptimeRobot:** Web Service (`render.yaml`, `healthCheckPath: /health`); `GET`/`HEAD /health` return `200 OK`, independent of any like API,
  nothing sensitive. The free plan has no persistent disk (data is lost on redeploy) — use a paid disk, Railway or a VPS. `Procfile` unchanged.
* **Railway:** `railway.json` (Dockerfile, health check, restart on failure); add a Volume on `/app/data`, `DB_PATH=/app/data/bot.db`.
* **Docker:** `docker compose up -d --build`.
* **Linux VPS:** commands under *Setup*; optional `deploy/free-fire-autolike.service` for systemd. SIGTERM/SIGINT shut down cleanly (scheduler, HTTP session, health server, database).
Run **one** instance per bot token.

## Layout
```
main.py  config.py  database.py
core/     client  like_api  api_store  autolike_store  scheduler  jsondoc  health
modules/  start help language admin autolike misc owner broadcast callbacks
utils/    buttons (ALL keyboards)  screens (ALL messages)  commands  helpers  decorators  permissions  formatters  timeutils  language  logs
strings/langs/  en  bn  hi  hinglish        tests/  pytest suite        deploy/  systemd unit
```
Tests: `pip install pytest pytest-asyncio && pytest`. Use responsibly and within Garena's terms and your API provider's rules.
