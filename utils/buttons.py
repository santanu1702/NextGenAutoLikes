"""
utils/buttons.py — EVERY inline keyboard in the bot is built here.

Buttons carry NO emoji. Labels come from the language files and use the bot's
symbol set (➥ ➻ ๏ » ➲). Fixed labels: back = "◁", home = "• HOME •".

Callback data scheme (all < 64 bytes):

    home            back to the welcome screen
    help            help menu
    hc:<cat>        one help category            (info | settings | admin | owner)
    lg:<origin>     language picker              (origin: h = home, p = help)
    sl:<code>:<o>   choose language <code>
    ap:y:<token>    confirm replacing a duplicate autolike API (ap:n = cancel)
    ad:<num>        owner: make API <num> the default
    close           delete this message
    noop            do nothing
"""
import random
from typing import Optional

import config
from utils.formatters import esc

# ── callback data ────────────────────────────────────────────────────────────
CB_HOME, CB_HELP, CB_CLOSE, CB_NOOP = "home", "help", "close", "noop"
CB_HELPCAT, CB_LANG, CB_SETLANG = "hc:", "lg:", "sl:"
CB_APICONF, CB_APIDEF = "ap:", "ad:"
KNOWN_CALLBACKS = (CB_HOME, CB_HELP, CB_CLOSE, CB_NOOP)
KNOWN_PREFIXES = (CB_HELPCAT, CB_LANG, CB_SETLANG, CB_APICONF, CB_APIDEF)
HELP_CATEGORIES = ("info", "settings", "admin", "owner")

# symbols used for language-picker rows
SYM_CURRENT, SYM_OTHER = "➲", "๏"


def is_known_callback(data: str | None) -> bool:
    return bool(data) and (data in KNOWN_CALLBACKS or data.startswith(KNOWN_PREFIXES))


def random_style() -> Optional[str]:
    return random.choice(["success", "danger", None])


def _attrs(style: Optional[str]) -> str:
    return f' style="{style}"' if style else ""


def _cb(text: str, data: str, style=None) -> str:
    return f'<tg-button type="callback_data"{_attrs(style)} data="{data}">{text}</tg-button>'


def _url(text: str, url: str, style=None) -> str:
    return f'<tg-button type="url"{_attrs(style)} url="{url}">{text}</tg-button>'


def _row(*buttons: str) -> str:
    return "<tg-button-row>" + "".join(buttons) + "</tg-button-row>"


def _lbl(lang: Optional[dict], key: str, default: str) -> str:
    return esc((lang or {}).get(key, default))


# ── keyboards ────────────────────────────────────────────────────────────────
def start_kb(lang: Optional[dict] = None) -> str:
    """Welcome screen: Support|Updates, Help, Owner, Language (in that order)."""
    return (
        _row(
            _url(_lbl(lang, "btn_support", "➥ support"), config.SUPPORT_URL, random_style()),
            _url(_lbl(lang, "btn_updates", "➥ updates"), config.UPDATES_URL, random_style()),
        )
        + _row(_cb(_lbl(lang, "btn_help", "➻ help & commands"), CB_HELP, random_style()))
        + _row(_url(_lbl(lang, "btn_owner", "➲ owner"), config.OWNER_URL, random_style()))
        + _row(_cb(_lbl(lang, "btn_language", "๏ language"), CB_LANG + "h", random_style()))
    )


def _home_close(lang) -> str:
    return _row(
        _cb(_lbl(lang, "btn_home", "• HOME •"), CB_HOME, random_style()),
        _cb(_lbl(lang, "btn_close", "• CLOSE •"), CB_CLOSE, "danger"),
    )


def help_menu_kb(lang: Optional[dict] = None, show_admin: bool = False, show_owner: bool = False) -> str:
    """Admin / owner categories are only listed for people who may use them."""
    cats = [("info", "hb_info", "» info"), ("settings", "hb_settings", "» settings")]
    if show_admin:
        cats.append(("admin", "hb_admin", "» admin"))
    if show_owner:
        cats.append(("owner", "hb_owner", "» owner"))
    btns = [_cb(_lbl(lang, k, d), CB_HELPCAT + c, random_style()) for c, k, d in cats]
    rows = "".join(_row(*btns[i:i + 2]) for i in range(0, len(btns), 2))
    return rows + _home_close(lang)


def help_category_kb(lang: Optional[dict] = None) -> str:
    return _row(
        _cb(_lbl(lang, "btn_back", "◁"), CB_HELP, random_style()),
        _cb(_lbl(lang, "btn_home", "• HOME •"), CB_HOME, random_style()),
    )


def language_kb(languages_present: dict, current: str, origin: str = "h",
                lang: Optional[dict] = None, row_width: int = 2) -> str:
    buttons = [
        _cb(esc(f"{SYM_CURRENT if code == current else SYM_OTHER} {name}"),
            f"{CB_SETLANG}{code}:{origin}", random_style())
        for code, name in languages_present.items()
    ]
    html = "".join(_row(*buttons[i:i + 2]) for i in range(0, len(buttons), row_width))
    back_target = CB_HELP if origin == "p" else CB_HOME
    html += _row(
        _cb(_lbl(lang, "btn_back", "◁"), back_target, random_style()),
        _cb(_lbl(lang, "btn_close", "• CLOSE •"), CB_CLOSE, "danger"),
    )
    return html


def api_confirm_kb(token: str, lang: Optional[dict] = None) -> str:
    return _row(
        _cb(_lbl(lang, "btn_replace", "➲ replace"), f"{CB_APICONF}y:{token}", "danger"),
        _cb(_lbl(lang, "btn_cancel", "» cancel"), f"{CB_APICONF}n:{token}", random_style()),
    )


def api_list_kb(apis: list, default_num: Optional[str], lang: Optional[dict] = None) -> str:
    """apis: [(num, enabled)]. One 'make default' button per enabled non-default API."""
    btns = [
        _cb(esc((lang or {}).get("btn_setdefault", "➲ set api {0} as default").format(num)),
            f"{CB_APIDEF}{num}", "success")
        for num, enabled in apis if enabled and num != default_num
    ]
    rows = "".join(_row(*btns[i:i + 2]) for i in range(0, len(btns), 2))
    return rows + _row(_cb(_lbl(lang, "btn_close", "• CLOSE •"), CB_CLOSE, "danger"))
