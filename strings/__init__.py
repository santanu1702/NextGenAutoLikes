"""
Language system
---------------
Every user-facing string lives in strings/langs/<code>.yml.

  name:        label shown in the language picker (required)
  order:       position in the picker (optional)
  smallcaps:   true -> visible text is converted to Unicode small caps at load
               time (only meaningful for Latin-script languages)

Missing keys fall back to English, so a half-finished translation never crashes
the bot. A broken file is skipped (logged) and everybody else keeps working.
The UI uses no emoji at all (see tests/test_ui_rules.py); text symbols are ➥ ➻ ๏ » ➲.
"""
import logging
import os
import re

import yaml

import config
from utils.formatters import small_caps

log = logging.getLogger("FFLike.strings")

_LANGS_DIR = os.path.join(os.path.dirname(__file__), "langs")
_CODE_RE = re.compile(r"^[a-z]{2,10}$")
# dict keys whose values must never be restyled (commands, usage, examples, labels)
_RAW_KEYS = {"name", "cmd", "usage", "example", "order", "smallcaps", "btn_home", "btn_back", "btn_close"}

DEFAULT_LANG = config.DEFAULT_LANG
languages: dict[str, dict] = {}          # code -> strings
languages_present: dict[str, str] = {}   # code -> picker label (ordered)


def _walk(value, fn, key=None):
    if key in _RAW_KEYS:
        return value
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [_walk(v, fn) for v in value]
    if isinstance(value, dict):
        return {k: _walk(v, fn, k) for k, v in value.items()}
    return value


def _load_one(path: str):
    try:
        with open(path, encoding="utf8") as f:
            data = yaml.safe_load(f) or {}
    except Exception as e:
        log.warning("[strings] %s is not valid YAML, skipping: %s", os.path.basename(path), e)
        return None
    if not isinstance(data, dict) or not data.get("name"):
        log.warning("[strings] %s has no top-level 'name:', skipping", os.path.basename(path))
        return None
    return data


def _finish(data: dict) -> dict:
    if data.get("smallcaps"):
        data = _walk(data, small_caps)
    return data


def load_all() -> None:
    languages.clear()
    languages_present.clear()

    en_path = os.path.join(_LANGS_DIR, f"{DEFAULT_LANG}.yml")
    base = _load_one(en_path) if os.path.exists(en_path) else None
    if base is None:
        raise RuntimeError(f"{en_path} is missing or broken — the bot needs it to run.")

    raw: dict[str, dict] = {DEFAULT_LANG: base}
    for filename in sorted(os.listdir(_LANGS_DIR)):
        code = filename[:-4]
        if not filename.endswith(".yml") or code == DEFAULT_LANG:
            continue
        if not _CODE_RE.match(code):
            log.warning("[strings] '%s' is not a valid language code, skipping", filename)
            continue
        data = _load_one(os.path.join(_LANGS_DIR, filename))
        if data is not None:
            raw[code] = data

    for code, data in raw.items():
        merged = dict(base)
        merged.update(data)
        # smallcaps is per-file, never inherited from English
        merged["smallcaps"] = bool(data.get("smallcaps"))
        languages[code] = _finish(merged)

    for code in sorted(languages, key=lambda c: (languages[c].get("order", 99), c)):
        languages_present[code] = languages[code]["name"]


def get_string(code: str) -> dict:
    return languages.get(code) or languages[DEFAULT_LANG]


load_all()
