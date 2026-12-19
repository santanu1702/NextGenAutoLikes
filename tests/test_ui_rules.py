import glob
import os
import re

import pytest
import yaml

import config
import strings
from tests.helpers import EMOJI_RE, build_all_screens, matching_handlers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ["en", "bn", "hi", "hinglish"]
SYMBOLS = set("➥➻๏»➲")


def strings_in(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, list):
        for x in v: yield from strings_in(x)
    elif isinstance(v, dict):
        for x in v.values(): yield from strings_in(x)


# ── no emoji, anywhere ───────────────────────────────────────────────────────
@pytest.mark.parametrize("code", LANGS)
def test_language_files_contain_no_emoji_or_premium_emoji_tags(code):
    data = yaml.safe_load(open(f"{ROOT}/strings/langs/{code}.yml", encoding="utf8"))
    for s in strings_in(data):
        assert not EMOJI_RE.search(s), (code, s)
        assert "<emoji" not in s and "tg-emoji" not in s, (code, s)


@pytest.mark.parametrize("code", LANGS)
def test_every_rendered_message_and_button_is_emoji_free(code):
    screens_ = build_all_screens(code)
    assert len(screens_) > 40
    for body, kbd in screens_:
        assert not EMOJI_RE.search(body + kbd) and "emoji" not in (body + kbd).lower().replace("emojis", "")


def test_source_and_docs_contain_no_emoji():
    files = [f for f in glob.glob(f"{ROOT}/**/*", recursive=True)
             if f.endswith((".py", ".md", ".yml", ".yaml", ".sample", ".json")) and "/tests/" not in f and "__pycache__" not in f]
    assert files
    for f in files:
        assert not EMOJI_RE.search(open(f, encoding="utf8").read()), f
    assert not os.path.exists(f"{ROOT}/utils/emoji.py")
    assert not hasattr(config, "PREMIUM_EMOJI")


def test_bot_command_menu_uses_symbols_only():
    import main
    for cmd, desc in main.COMMANDS:
        assert not EMOJI_RE.search(desc)


# ── headings, symbols, back / home ───────────────────────────────────────────
@pytest.mark.parametrize("code", LANGS)
def test_all_headings_are_bold(code):
    n = 0
    for body, _ in build_all_screens(code):
        for inner in re.findall(r"<h[1-6]>(.*?)</h[1-6]>", body):
            n += 1
            assert inner.startswith("<b>") and inner.endswith("</b>"), inner
        for summary in re.findall(r"<summary>(.*?)</summary>", body):
            assert summary.startswith("<b>"), summary
    assert n > 30


@pytest.mark.parametrize("code", LANGS)
def test_back_and_home_buttons_use_the_specified_labels(code):
    lang = strings.get_string(code)
    assert lang["btn_back"] == "◁" and lang["btn_home"] == "• HOME •"
    from utils import buttons as kb
    help_cat = kb.help_category_kb(lang)
    assert re.search(r'data="help">◁</tg-button>', help_cat) and re.search(r'data="home">• HOME •</tg-button>', help_cat)
    assert 'data="home">• HOME •<' in kb.help_menu_kb(lang)
    for origin, target in (("h", "home"), ("p", "help")):
        assert f'data="{target}">◁</tg-button>' in kb.language_kb(strings.languages_present, "en", origin, lang)


def test_symbols_are_used_and_only_these_decorative_ones():
    en = strings.get_string("en")
    joined = " ".join(strings_in(yaml.safe_load(open(f"{ROOT}/strings/langs/en.yml", encoding="utf8"))))
    for sym in SYMBOLS:
        assert sym in joined, sym
    assert en["btn_help"].startswith("➻") and en["btn_support"].startswith("➥")


# ── old /like system is gone; no duplicate / conflicting handlers ────────────
def test_old_like_system_removed_everywhere():
    assert not os.path.exists(f"{ROOT}/modules/like.py")
    from utils import screens
    for name in ("like_usage", "like_result"):
        assert not hasattr(screens, name)
    import database
    assert not hasattr(database.Database, "all_user_ids")
    for code in LANGS:
        lang = strings.get_string(code)
        for gone in ("like_usage_title", "like_not_configured", "like_success_title", "like_nolikes_title",
                     "like_failed_title", "kv_remaining", "hb_like", "bc_empty"):
            assert gone not in lang, gone
        assert "like" not in lang["help_categories"]
    for attr in ("START_PHOTO", "LIKE_API_URL", "LIKE_API_KEY", "LIKE_API_TIMEOUT", "PREMIUM_EMOJI"):
        assert not hasattr(config, attr), attr


COMMAND_OWNERS = {
    "start": "start_cmd", "help": "help_cmd", "language": "language_cmd", "lang": "language_cmd", "ping": "ping_cmd",
    "regions": "regions_cmd", "likeff ind 14160011100": "likeff_cmd",
    "addautolikeapi 1 https://a.io/l?uid={uid}&region={region}": "addapi_cmd",
    "autolike ind 1234567890 100 123456789": "autolike_cmd", "autolikeapilist": "apilist_cmd",
    "stats": "stats_cmd", "broadcast hello": "broadcast_cmd",
}


@pytest.mark.parametrize("cmd,owner", list(COMMAND_OWNERS.items()))
async def test_each_command_has_exactly_one_handler_with_and_without_slash(cmd, owner):
    assert await matching_handlers("/" + cmd) == [owner]
    if cmd.split()[0] not in ("start", "help", "language", "lang", "ping", "regions", "stats"):      # no-slash forms promised for the new commands
        assert await matching_handlers(cmd) == [owner]


async def test_start_without_slash_works_in_private_only_and_like_matches_nothing():
    assert await matching_handlers("start") == ["start_cmd"]
    assert await matching_handlers("/start@mybot") == ["start_cmd"]
    assert await matching_handlers("start", private=False) == []          # plain word in a group chat: ignored
    assert await matching_handlers("/start", private=False) == ["start_cmd"]
    for text in ("/like ind 14160011100", "like ind 14160011100", "/likes", "/autolikes ind 1 2"):
        assert await matching_handlers(text) == [], text


def test_config_cleanup_and_images():
    assert config.START_PHOTOS == ["https://files.catbox.moe/jgt2vm.png"]
    assert config.PING_IMG_URL == "https://files.catbox.moe/ddzvc0.jpg"
    assert config.AUTOLIKE_TIME == "04:00"
