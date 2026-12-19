"""
core/jsondoc.py — one JSON document stored under one key of the existing
database (`settings` table). Shared by the API store and the autolike store.

  * an unreadable/mis-shaped document is treated as empty for READS and is
    backed up to `<key>.corrupt.<timestamp>` before anything is WRITTEN, so
    corruption never silently destroys data;
  * callers mutate the loaded dict and write it back whole, so keys/entries
    they do not know about are preserved verbatim.
"""
import json
import logging
import time
from typing import Callable, Optional

from database import Database

log = logging.getLogger("FFLike.jsondoc")


class JsonDoc:
    def __init__(self, database: Database, key: str, shape_ok: Callable[[dict], bool]):
        self._db, self.key, self._shape_ok = database, key, shape_ok

    async def read(self) -> tuple[dict, bool, Optional[str]]:
        """-> (document, corrupt?, raw text)"""
        raw = await self._db.get_setting(self.key)
        if raw is None:
            return {}, False, None
        try:
            cfg = json.loads(raw)
            if not isinstance(cfg, dict) or not self._shape_ok(cfg):
                raise ValueError("unexpected shape")
            return cfg, False, raw
        except ValueError:
            log.error("Stored document %r is unreadable; treating it as empty (it will be backed up before any write).", self.key)
            return {}, True, raw

    async def write(self, cfg: dict, corrupt: bool, raw: Optional[str]) -> None:
        if corrupt and raw is not None:
            await self._db.set_setting(f"{self.key}.corrupt.{int(time.time())}", raw)
        await self._db.set_setting(self.key, json.dumps(cfg, ensure_ascii=False, indent=2))
