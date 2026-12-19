"""
core/api_store.py — persistent Autolike API configuration.

Stored as ONE JSON document in the existing database (table `settings`, key
`autolike_config`), shaped like:

    {"autolike_apis": {"1": {"url": "...", "enabled": true}, ...},
     "default_autolike_api": "1"}

Safety:
  * all read-modify-write cycles run under one lock and one DB write;
  * unknown keys/entries in the document are preserved verbatim;
  * an unreadable (corrupt) document is NEVER overwritten silently — a copy is
    saved under `autolike_config.corrupt.<timestamp>` before anything is written;
  * URLs/keys are never logged.
"""
import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

from core.jsondoc import JsonDoc
from database import Database, db as _default_db

log = logging.getLogger("FFLike.apis")
KEY = "autolike_config"


@dataclass
class ApiEntry:
    num: str
    url: str
    enabled: bool = True


@dataclass
class AddResult:
    status: str            # added | updated | unchanged | exists
    is_default: bool = False


def _valid_entry(e) -> bool:
    return isinstance(e, dict) and isinstance(e.get("url"), str) and e["url"] != ""


class ApiStore:
    def __init__(self, database: Database | None = None):
        self._db = database or _default_db
        self._doc = JsonDoc(self._db, KEY, lambda cfg: isinstance(cfg.get("autolike_apis", {}), dict))
        self._lock = asyncio.Lock()

    # ── low level ────────────────────────────────────────────────────────────
    async def _read(self) -> tuple[dict, bool, Optional[str]]:
        return await self._doc.read()

    async def _write(self, cfg: dict, corrupt: bool, raw: Optional[str]) -> None:
        await self._doc.write(cfg, corrupt, raw)

    @staticmethod
    def _sorted_nums(apis: dict) -> list[str]:
        return sorted(apis, key=lambda n: (0, int(n)) if str(n).isdigit() else (1, str(n)))

    # ── reads ────────────────────────────────────────────────────────────────
    async def list_apis(self) -> list[ApiEntry]:
        cfg, _, _ = await self._read()
        apis = cfg.get("autolike_apis", {})
        return [ApiEntry(n, apis[n]["url"], bool(apis[n].get("enabled", True)))
                for n in self._sorted_nums(apis) if _valid_entry(apis[n])]

    async def default_num(self) -> Optional[str]:
        cfg, _, _ = await self._read()
        d = cfg.get("default_autolike_api")
        return str(d) if d not in (None, "") else None

    async def get_default(self) -> Optional[ApiEntry]:
        """The selected default API, only if it exists and is enabled."""
        cfg, _, _ = await self._read()
        d = cfg.get("default_autolike_api")
        e = cfg.get("autolike_apis", {}).get(str(d)) if d not in (None, "") else None
        if _valid_entry(e) and e.get("enabled", True):
            return ApiEntry(str(d), e["url"], True)
        return None

    # ── writes ───────────────────────────────────────────────────────────────
    async def add(self, num: str, url: str, replace: bool = False) -> AddResult:
        async with self._lock:
            cfg, corrupt, raw = await self._read()
            apis = cfg.setdefault("autolike_apis", {})
            cur = apis.get(num)
            if _valid_entry(cur):
                if cur["url"] == url:
                    return AddResult("unchanged", cfg.get("default_autolike_api") == num)
                if not replace:
                    return AddResult("exists", cfg.get("default_autolike_api") == num)
                cur["url"], cur["enabled"] = url, True
                status = "updated"
            else:
                apis[num] = {"url": url, "enabled": True}
                status = "added"
            d = cfg.get("default_autolike_api")
            d_ok = d not in (None, "") and _valid_entry(apis.get(str(d))) and apis[str(d)].get("enabled", True)
            if not d_ok:                                    # first usable API becomes the default
                cfg["default_autolike_api"] = num
            await self._write(cfg, corrupt, raw)
            return AddResult(status, cfg["default_autolike_api"] == num)

    async def set_default(self, num: str) -> str:
        """-> ok | same | missing | disabled"""
        async with self._lock:
            cfg, corrupt, raw = await self._read()
            e = cfg.get("autolike_apis", {}).get(num)
            if not _valid_entry(e):
                return "missing"
            if not e.get("enabled", True):
                return "disabled"
            if cfg.get("default_autolike_api") == num:
                return "same"
            cfg["default_autolike_api"] = num
            await self._write(cfg, corrupt, raw)
            return "ok"


store = ApiStore()
