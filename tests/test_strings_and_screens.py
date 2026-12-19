import re
import yaml, os

import config
import strings
from nextgram.rich_ui import _input_rich
from utils import buttons as kb, screens
from utils.formatters import small_caps

LANGS = ["en", "bn", "hi", "hinglish"]
D = os.path.join(os.path.dirname(strings.__file__), "langs")


def raw(code):
    return yaml.safe_load(open(f"{D}/{code}.yml", encoding="utf8"))


def shape(v):
    if isinstance(v, dict):
        return {k: shape(x) for k, x in v.items()}
    if isinstance(v, list):
        return [shape(x) for x in v]
    return None


def placeholders(s):
    return sorted(re.findall(r"\{\d*\}", s)) if isinstance(s, str) else None


def flat(v, path=""):
    if isinstance(v, dict):
        for k, x in v.items():
            yield from flat(x, f"{path}.{k}")
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from flat(x, f"{path}[{i}]")
    else:
        yield path, v


def test_exactly_four_languages_in_order():
    assert list(strings.languages_present) == ["en", "bn", "hi", "hinglish"]
    assert strings.languages_present == {"en": "English", "bn": "বাংলা", "hi": "हिन्दी", "hinglish": "Hinglish"}


def test_every_language_has_identical_structure_and_placeholders():
    base = raw("en")
    for code in LANGS[1:]:
        r = raw(code)
        assert shape(r) == shape(base), code
        for (p1, v1), (p2, v2) in zip(flat(base), flat(r)):
            assert placeholders(v1) == placeholders(v2), (code, p1, v1, v2)


def test_scripts():
    deva, beng = re.compile("[\u0900-\u0963\u0966-\u097F]"), re.compile("[\u0980-\u09FF]")
    for path, v in flat(raw("hinglish")):
        if isinstance(v, str):
            assert not deva.search(v) and not beng.search(v), path
    hi_text = " ".join(v for _, v in flat(raw("hi")) if isinstance(v, str))
    bn_text = " ".join(v for _, v in flat(raw("bn")) if isinstance(v, str))
    assert deva.search(hi_text) and not beng.search(hi_text)
    assert beng.search(bn_text) and not deva.search(bn_text)


def test_small_caps_preserves_markup():
    out = small_caps('<b>hello {0}</b> <code>/like abc</code> &amp; <emoji id="1">🔥</emoji> https://t.me/x')
    assert "ʜᴇʟʟᴏ" in out and "{0}" in out and "/like abc" in out and "&amp;" in out
    assert 'id="1"' in out and "https://t.me/x" in out


def test_all_screens_build_and_are_valid_rich_html():
    for code in LANGS:
        lang = strings.get_string(code)
        from core.like_api import LikeResult
        from core.api_store import ApiEntry
        ok = LikeResult("success", "ZEXXY⁰³³⁶²<b>", "3", "IND", "14160011100", 8533, 8633, 100)
        zero = LikeResult("no_likes", "ZEXXY", "3", "IND", "14160011100", 8633, 8633, 0)
        built = [
            screens.likeff_result(lang, ok), screens.likeff_result(lang, zero), screens.likeff_usage(lang),
            screens.addapi_usage(lang), screens.addapi_saved(lang, "1", "https://a.io/l?uid={uid}&region={region}&key=S", "added", True),
            screens.addapi_unchanged(lang, "1"), screens.addapi_duplicate(lang, "1", "abcd1234"), screens.addapi_cancelled(lang),
            screens.apilist(lang, [ApiEntry("1", "https://a.io/l?uid={uid}&region={region}"), ApiEntry("2", "https://b.io/l?uid={uid}&server_name={server}", False)], "1"),
            screens.apilist(lang, [], None),
            screens.help_menu(lang, 1, "A", True, True),
            screens.welcome(lang, 1, "A<b>"), screens.help_menu(lang, 1, "A"),
            screens.language_menu(lang, code, "h"), screens.language_menu(lang, code, "p"),
            screens.regions(lang), screens.ping(lang, 12.3, 4000, True),
            screens.stats(lang, dict(users=1, total=2, today=1, success=1, failed=1)),
        ] + [screens.help_category(lang, c) for c in kb.HELP_CATEGORIES]
        for k in ["like_bad_region", "like_busy", "like_empty_response", "like_timeout",
                  "like_unreachable", "like_api_error", "like_bad_response", "err_generic", "err_owner_only",
                  "err_admin_only", "likeff_no_api", "addapi_bad_num"]:
            built.append(screens.error(lang, k, "X") if k == "like_bad_region" else screens.error(lang, k))
        for body, keyboard in built:
            assert _input_rich(body + keyboard).html
        assert "A&lt;b&gt;" in screens.welcome(lang, 1, "A<b>")[0]          # names are escaped


def test_welcome_sections_and_button_order():
    lang = strings.get_string("en")
    body, keyboard = screens.welcome(lang, 1, "Bob")
    i = [body.index(lang[k]) for k in ("features_heading", "why_heading", "support_heading")]
    assert i == sorted(i)
    urls = re.findall(r'url="([^"]+)"', keyboard)
    assert urls == ["https://t.me/TheRealSanatani", "https://t.me/FreeFireOfficialCommunity", "https://t.me/TheRealSanatani"]
    datas = re.findall(r'data="([^"]+)"', keyboard)
    assert datas == ["help", "lg:h"]
    order = [m.start() for m in re.finditer(r'url="|data="', keyboard)]
    assert len(order) == 5


def test_every_callback_data_is_valid_and_known():
    lang = strings.get_string("en")
    htmls = [screens.welcome(lang, 1, "x")[1], screens.help_menu(lang, 1, "x")[1], screens.help_category(lang, "info")[1],
             screens.language_menu(lang, "en", "h")[1], screens.language_menu(lang, "en", "p")[1]]
    from core.api_store import ApiEntry
    htmls += [screens.help_menu(lang, 1, "x", True, True)[1], screens.addapi_duplicate(lang, "1", "abcd1234")[1],
              screens.apilist(lang, [ApiEntry("1", "https://a.io/l?uid={uid}&region={region}"), ApiEntry("2", "https://b.io/l?uid={uid}&region={server}")], "1")[1]]
    for h in htmls:
        for d in re.findall(r'data="([^"]+)"', h):
            assert len(d.encode()) <= 64 and kb.is_known_callback(d), d
    assert not kb.is_known_callback("garbage") and not kb.is_known_callback(None)


def test_help_menu_hides_admin_and_owner_categories_from_others():
    lang = strings.get_string("en")
    cats = lambda kbd: re.findall(r'data="hc:(\w+)"', kbd)
    assert cats(screens.help_menu(lang, 1, "x")[1]) == ["info", "settings"]
    assert cats(screens.help_menu(lang, 1, "x", True, False)[1]) == ["info", "settings", "admin"]
    assert cats(screens.help_menu(lang, 1, "x", True, True)[1]) == ["info", "settings", "admin", "owner"]


def test_commands_documented_in_every_language_and_old_like_removed():
    for code in LANGS:
        lang = strings.get_string(code)
        cats = {c: [x["cmd"] for x in v["cmds"]] for c, v in lang["help_categories"].items()}
        assert cats == {"info": ["/start", "/help", "/ping", "/regions"], "settings": ["/language"],
                        "admin": ["/likeff", "/addautolikeapi"],
                        "owner": ["/autolike", "/autolikeapilist", "/stats", "/broadcast"]}, code
        assert "/like" not in sum(cats.values(), [])
        assert "/autolike" in screens.help_category(lang, "owner")[0]
