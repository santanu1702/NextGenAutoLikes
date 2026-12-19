"""
core/like_api.py — Autolike API client.

The API URL is a template stored in the database (see core/api_store.py):

    https://host/like?uid={uid}&server_name={server}
    https://host/like?uid={uid}&server_name={server}&key=SECRET
    https://host/like?uid={uid}&region={region}
    https://host/like?uid={uid}&region={region}&key=SECRET

{region} and {server} both receive the supplied region. Placeholders are replaced
in place; the rest of the URL (every other query parameter, keys, order) is left
byte-for-byte as stored. Nothing is ever appended, so no duplicate parameters.

SECURITY: URLs contain API keys. They are never logged and never put in an
exception message that could reach a user.
"""
import asyncio
import ipaddress
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import quote, urlsplit

import aiohttp
from yarl import URL

log = logging.getLogger("FFLike.api")

# Internal HTTP settings (deliberately not environment variables).
HTTP_TIMEOUT = 30.0
CONNECT_TIMEOUT = 10.0
CONNECT_RETRIES = 1
MAX_REDIRECTS = 3
MAX_BODY = 1 << 20
MAX_URL_LEN = 2000

PLACEHOLDERS = ("uid", "region", "server")
_BRACES = re.compile(r"\{([^{}]*)\}")
_SUBST = re.compile(r"\{(uid|region|server)\}")


# ── errors ───────────────────────────────────────────────────────────────────
class LikeApiError(Exception):
    """`kind` selects the translated message. Never put URLs in .detail."""
    kind = "api_error"

    def __init__(self, detail: str = ""):
        super().__init__(detail)
        self.detail = detail


class ApiTimeout(LikeApiError):
    kind = "timeout"


class ApiUnreachable(LikeApiError):
    kind = "unreachable"


class ApiHTTPError(LikeApiError):
    kind = "api_error"

    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class ApiBadResponse(LikeApiError):
    """The reply was received but cannot be used (see subclasses)."""
    kind = "bad_response"


class ApiEmptyResponse(ApiBadResponse):
    kind = "empty"


class ApiBadJson(ApiBadResponse):
    kind = "bad_json"


class ApiBadFormat(ApiBadResponse):
    kind = "bad_format"


class ApiUrlError(ValueError):
    """Raised by validate_api_url(); `code` selects the translated reason."""

    def __init__(self, code: str, extra: str = ""):
        super().__init__(code)
        self.code = code
        self.extra = extra


# ── URL validation / building ────────────────────────────────────────────────
def placeholders_in(url: str) -> set[str]:
    return set(_BRACES.findall(url))


def validate_api_url(url: str, allow_private: bool = False) -> str:
    """Return the URL unchanged if it is a usable template, else raise ApiUrlError."""
    if not url or len(url) > MAX_URL_LEN:
        raise ApiUrlError("length")
    if any(c.isspace() or ord(c) < 32 for c in url):
        raise ApiUrlError("whitespace")
    try:
        parts = urlsplit(url)
        parts.port                                          # raises ValueError on a bad port
    except ValueError:
        raise ApiUrlError("host")
    if parts.scheme not in ("http", "https"):
        raise ApiUrlError("scheme")
    host = parts.hostname
    if not host or "{" in parts.netloc or "}" in parts.netloc:
        raise ApiUrlError("host")
    if parts.username or parts.password:
        raise ApiUrlError("userinfo")

    found = placeholders_in(url)
    unknown = sorted(p for p in found if p not in PLACEHOLDERS)
    if unknown:
        raise ApiUrlError("placeholder", "{" + unknown[0] + "}")
    if "uid" not in found:
        raise ApiUrlError("no_uid")
    if not ({"region", "server"} & found):
        raise ApiUrlError("no_region")
    if re.search(r"[{}]", _SUBST.sub("", url)):
        raise ApiUrlError("placeholder", "{}")

    if not allow_private and _is_private_host(host):
        raise ApiUrlError("private_host")
    return url


def _is_private_host(host: str) -> bool:
    h = host.lower().rstrip(".")
    if h == "localhost" or h.endswith((".local", ".localhost", ".internal")):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    return not ip.is_global


def build_request_url(template: str, uid: str, region: str) -> str:
    """Replace {uid}/{region}/{server} only. {region} and {server} = same region."""
    values = {"uid": uid, "region": region, "server": region}
    return _SUBST.sub(lambda m: quote(str(values[m.group(1)]), safe=""), template)


# ── result ───────────────────────────────────────────────────────────────────
@dataclass
class LikeResult:
    outcome: str                       # success (given > 0) | no_likes (given == 0)
    nickname: str = "—"
    level: str = "—"
    region: str = "—"
    uid: str = "—"
    likes_before: int = 0
    likes_after: int = 0
    likes_added: int = 0               # LikesGivenByAPI
    message: Optional[str] = None
    raw: dict = field(default_factory=dict, repr=False)


def _to_int(v: Any) -> Optional[int]:
    """int from int / whole float / numeric string. 0 is a VALID value; only
    None, bool and non-numbers give None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else None
    if isinstance(v, str):
        t = v.strip().replace(",", "")
        if re.fullmatch(r"-?\d{1,15}", t):
            return int(t)
    return None


def _norm(key: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


_ALIASES = {
    "given": ("likesgivenbyapi", "likesgiven", "likesadded", "givenlikes"),
    "after": ("likesaftercommand", "likesafter", "likesafterapi"),
    "before": ("likesbeforecommand", "likesbefore", "likesbeforeapi"),
    "nickname": ("playernickname", "nickname", "playername", "name"),
    "level": ("level", "playerlevel"),
    "region": ("region", "servername", "server"),
    "uid": ("uid", "playeruid", "accountid"),
}
_WRAPPERS = ("data", "result", "response", "player", "info")


def _find(d: dict, names: tuple):
    """First present value (None counts as absent, 0/''/False do NOT)."""
    for n in names:
        if n in d and d[n] is not None:
            return d[n]
    return None


def _unwrap(data: Any) -> dict:
    """Return the dict that holds the fields. The root must be an object (or a
    list whose first item is one); nested data/result/response objects are
    searched if the root itself lacks the like counters."""
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        raise ApiBadFormat(f"root is {type(data).__name__}, not an object")
    flat = {_norm(k): v for k, v in data.items()}
    if _find(flat, _ALIASES["given"]) is None:
        for w in _WRAPPERS:
            inner = flat.get(w)
            if isinstance(inner, list) and inner and isinstance(inner[0], dict):
                inner = inner[0]
            if isinstance(inner, dict):
                inner_flat = {_norm(k): v for k, v in inner.items()}
                if _find(inner_flat, _ALIASES["given"]) is not None:
                    return inner_flat
    return flat


def parse_response(data: Any) -> LikeResult:
    """Read the like counters (+ player info) from the API's JSON.

    Required: LikesGivenByAPI, LikesbeforeCommand, LikesafterCommand (numbers; 0 is
    fine). PlayerNickname / Level / Region / UID are shown when present and as "—"
    when the API omits them. Anything else -> ApiBadFormat; nothing is invented."""
    d = _unwrap(data)
    given = _to_int(_find(d, _ALIASES["given"]))
    before = _to_int(_find(d, _ALIASES["before"]))
    after = _to_int(_find(d, _ALIASES["after"]))
    if given is None or before is None or after is None:
        raise ApiBadFormat("like counters missing or not numeric")
    if given < 0:
        raise ApiBadFormat("negative likes given")

    def text(key):
        v = _find(d, _ALIASES[key])
        t = str(v).strip() if v is not None else ""
        return t or "—"

    uid_raw = _find(d, _ALIASES["uid"])
    uid = _to_int(uid_raw)
    return LikeResult(
        outcome="success" if given > 0 else "no_likes",
        nickname=text("nickname"), level=text("level"), region=text("region"),
        uid=str(uid) if uid is not None else (str(uid_raw).strip() if uid_raw is not None else "—"),
        likes_before=before, likes_after=after, likes_added=given,
        raw=data if isinstance(data, dict) else {},
    )


# ── sanitized diagnostics ────────────────────────────────────────────────────
_SECRET_PARAMS = {"key", "api_key", "apikey", "token", "access_token", "secret", "password", "auth", "sig", "signature"}


def _secrets_in(template: str) -> list[str]:
    out = []
    for pair in urlsplit(template).query.split("&"):
        name, _, value = pair.partition("=")
        if name.lower() in _SECRET_PARAMS and value and "{" not in value:
            out.append(value)
    return out


def redact(text: str, template: str) -> str:
    """Remove API-key values (as stored in the template) from any text we might log."""
    for secret in _secrets_in(template):
        text = text.replace(secret, "***")
        text = text.replace(quote(secret, safe=""), "***")
    return text


def _describe_reply(status: int, ctype: str, body: bytes, data: Any = None) -> str:
    keys = ""
    if isinstance(data, dict):
        keys = " keys=" + ",".join(sorted(str(k) for k in data)[:15])
    elif data is not None:
        keys = f" root={type(data).__name__}"
    return f"http={status} type={ctype or '-'} bytes={len(body)}{keys}"


# ── client ───────────────────────────────────────────────────────────────────
_session: Optional[aiohttp.ClientSession] = None


def _get_session() -> aiohttp.ClientSession:
    """One shared session -> connection reuse across requests."""
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT, connect=CONNECT_TIMEOUT),
            connector=aiohttp.TCPConnector(limit=20, ttl_dns_cache=300),
            headers={"Accept": "application/json", "User-Agent": "FreeFireAutolikeBot/2"},
        )
    return _session


async def close() -> None:
    global _session
    if _session is not None and not _session.closed:
        await _session.close()
    _session = None


async def _read_body(resp: aiohttp.ClientResponse) -> bytes:
    """Read the WHOLE body (up to MAX_BODY). Never use content.read(n): it returns
    only what has arrived so far, which truncated chunked replies mid-JSON."""
    chunks, total = [], 0
    async for chunk in resp.content.iter_chunked(65536):
        total += len(chunk)
        if total > MAX_BODY:
            raise ApiBadFormat("reply too large")
        chunks.append(chunk)
    return b"".join(chunks)


async def send_like(api_template: str, uid: str, region: str) -> LikeResult:
    """GET the selected API once. Only the template passed in is called.
    Raises LikeApiError subclasses (never anything else), with sanitized details."""
    try:
        target = URL(build_request_url(api_template, uid, region))
    except Exception:
        raise ApiBadFormat("bad url") from None

    session = _get_session()
    attempts = 1 + CONNECT_RETRIES
    for attempt in range(attempts):
        status, ctype, body = 0, "", b""
        try:
            async with session.get(target, max_redirects=MAX_REDIRECTS) as resp:
                status, ctype = resp.status, resp.headers.get("Content-Type", "")
                body = await _read_body(resp)
            if status >= 400:
                log.warning("API reply rejected: %s", _describe_reply(status, ctype, body))
                log.debug("API error body: %s", redact(body[:200].decode("utf-8", "replace"), api_template))
                raise ApiHTTPError(status)
            text = body.decode("utf-8-sig", "replace").strip()
            if not text:
                log.warning("API reply rejected: empty body (%s)", _describe_reply(status, ctype, body))
                raise ApiEmptyResponse("empty body")
            try:
                data = json.loads(text)
            except ValueError:
                log.warning("API reply rejected: invalid JSON (%s)", _describe_reply(status, ctype, body))
                log.debug("API body: %s", redact(text[:200], api_template))
                raise ApiBadJson("invalid JSON") from None
            try:
                result = parse_response(data)
            except ApiBadResponse as e:
                log.warning("API reply rejected: %s (%s)", e.detail, _describe_reply(status, ctype, body, data))
                log.debug("API body: %s", redact(text[:200], api_template))
                raise
            log.debug("API reply ok: %s given=%s", _describe_reply(status, ctype, body, data), result.likes_added)
            return result
        except aiohttp.ClientConnectorError as e:
            if attempt < attempts - 1:                       # nothing was sent -> safe to retry
                log.warning("API connect failed (attempt %d/%d), retrying", attempt + 1, attempts)
                await asyncio.sleep(1)
                continue
            raise ApiUnreachable(type(e).__name__) from None
        except asyncio.TimeoutError:
            raise ApiTimeout() from None                     # no retry: the like may have landed
        except LikeApiError:
            raise
        except Exception as e:                               # InvalidURL, TooManyRedirects, resets…
            log.warning("API request error: %s", type(e).__name__)
            raise ApiUnreachable(type(e).__name__) from None
    raise ApiUnreachable()
