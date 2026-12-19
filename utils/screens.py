"""
utils/screens.py — every user-facing message is composed here.
Each builder returns (body, keyboard) so handlers just send/edit it.

Style rules: no emoji; text symbols ➥ ➻ ๏ » ➲; every heading is bold; one
separator (utils.formatters.sep) between sections.
"""
from urllib.parse import urlsplit

import config
from nextgram import rich_details, rich_heading, rich_kv_table, rich_note, rich_table
from strings import languages_present
from utils import buttons as kb
from utils.formatters import code, esc, fmt_int, human_duration, sep
from utils.timeutils import pretty_time

SYM_LINE, SYM_HEAD, SYM_OK = "➥", "➻", "➲"


def h(text: str, level: int = 3) -> str:
    """Bold heading."""
    return rich_heading(f"<b>{text}</b>", level=level)


def _line(label: str, value: str, sym: str = SYM_LINE) -> str:
    return f"<p>{sym} {label}: <b>{value}</b></p>"


# ── welcome / help / language ────────────────────────────────────────────────
def welcome(lang: dict, uid: int, name: str):
    body = (
        rich_note(lang["greet"].format(uid, esc(name)) + lang["intro"].format(esc(config.BOT_NAME)))
        + rich_details(f"<b>{lang['features_heading']}</b>",
                       rich_table(lang["features_headers"], lang["features_rows"]), open=True)
        + rich_details(f"<b>{lang['why_heading']}</b>", lang["why_body"], open=True)
        + rich_details(f"<b>{lang['support_heading']}</b>", lang["support_body"], open=True)
    )
    return body, kb.start_kb(lang)


def help_menu(lang: dict, uid: int, name: str, show_admin: bool = False, show_owner: bool = False):
    body = h(lang["help_title"]) + rich_note(lang["help_note"].format(uid, esc(name)))
    return body, kb.help_menu_kb(lang, show_admin, show_owner)


def help_category(lang: dict, cat: str):
    data = lang["help_categories"].get(cat)
    if not data:
        return None
    body = h(data["title"]) + f"<p>{data['desc']}</p>"
    for c in data["cmds"]:
        body += f"<p><b>{code(c['cmd'])}</b> {SYM_LINE} {c['desc']}</p>" + rich_kv_table([
            (lang["kv_usage"], code(c["usage"])),
            (lang["kv_example"], code(c["example"])),
        ])
    return body, kb.help_category_kb(lang)


def language_menu(lang: dict, current: str, origin: str):
    body = (
        h(lang["lang_title"])
        + rich_note(lang["lang_pick"])
        + rich_note(lang["lang_current"].format(esc(languages_present.get(current, current))))
    )
    return body, kb.language_kb(languages_present, current, origin, lang)


# ── generic ──────────────────────────────────────────────────────────────────
def error(lang: dict, text_key: str, *fmt):
    text = lang[text_key].format(*fmt) if fmt else lang[text_key]
    return h(lang["err_title"]) + rich_note(text), ""


def regions(lang: dict):
    chips = " ".join(code(r) for r in config.REGIONS)
    return h(lang["regions_title"]) + lang["regions_note"].format(len(config.REGIONS)) + f"<p>{chips}</p>", ""


def ping(lang: dict, latency_ms: float, uptime: float, api_on: bool):
    return (
        h(lang["ping_title"])
        + rich_kv_table([
            (lang["kv_latency"], code(f"{latency_ms:.0f} ms")),
            (lang["kv_uptime"], code(human_duration(uptime))),
            (lang["kv_api"], lang["api_on"] if api_on else lang["api_off"]),
        ]),
        "",
    )


def stats(lang: dict, s: dict):
    return (
        h(lang["stats_title"])
        + rich_kv_table([
            (lang["kv_users"], fmt_int(s["users"])),
            (lang["kv_total"], fmt_int(s["total"])),
            (lang["kv_today"], fmt_int(s["today"])),
            (lang["kv_success"], fmt_int(s["success"])),
            (lang["kv_failed"], fmt_int(s["failed"])),
        ]),
        "",
    )


# ── /likeff (manual like) ────────────────────────────────────────────────────
def processing(lang: dict, uid: str, region: str):
    return h(lang["like_processing_title"]) + lang["like_processing_note"].format(esc(uid), esc(region)), ""


def likeff_usage(lang: dict):
    return (
        h(lang["likeff_usage_title"])
        + lang["likeff_usage_note"]
        + rich_kv_table([
            (lang["kv_usage"], code("/likeff <region> <uid>")),
            (lang["kv_example"], code("/likeff ind 14160011100")),
        ]),
        "",
    )


def likeff_result(lang: dict, r, uid=None, region=None, remaining=None):
    """Exact structure requested. Success only when LikesGivenByAPI > 0; a zero
    response is ALWAYS shown as failed. Every value comes from the API reply."""
    ok = r.likes_added > 0
    body = (
        h(lang["lf_ok_title" if ok else "lf_fail_title"])
        + sep()
        + _line(lang["lf_name"], esc(r.nickname))
        + _line(lang["lf_uid"], esc(r.uid))
        + _line(lang["lf_level"], esc(r.level))
        + _line(lang["lf_region"], esc(r.region))
        + _line(lang["lf_before"], esc(r.likes_before))
        + _line(lang["lf_given"], esc(r.likes_added))
        + _line(lang["lf_current"], esc(r.likes_after))
        + sep()
        + _line(lang["lf_status"], lang["lf_st_ok"] if ok else lang["lf_st_fail"], SYM_OK)
    )
    return body, ""


# ── /addautolikeapi ──────────────────────────────────────────────────────────
def addapi_usage(lang: dict):
    return (
        h(lang["addapi_usage_title"])
        + lang["addapi_usage_note"]
        + rich_kv_table([
            (lang["kv_usage"], code("/addautolikeapi <num> <api_url>")),
            (lang["kv_example"], code("/addautolikeapi 1 https://example.com/like?uid={uid}&region={region}")),
        ]),
        "",
    )


def addapi_bad_url(lang: dict, err):
    reason = lang["addapi_reasons"].get(err.code, lang["addapi_reasons"]["host"]).replace("{0}", esc(err.extra))
    return error(lang, "addapi_bad_url", reason)


_KEY_PARAMS = {"key", "api_key", "apikey", "token", "access_token"}


def url_has_key(url: str) -> bool:
    names = {p.split("=", 1)[0].lower() for p in urlsplit(url).query.split("&") if p}
    return bool(names & _KEY_PARAMS)


def addapi_saved(lang: dict, num: str, url: str, status: str, is_default: bool):
    """Deliberately does NOT echo the URL or key (admins are not owners)."""
    from core.like_api import placeholders_in
    phs = " ".join("{" + p + "}" for p in ("uid", "region", "server") if p in placeholders_in(url))
    title = lang["addapi_updated_title" if status == "updated" else "addapi_saved_title"]
    body = (
        h(title)
        + rich_kv_table([
            (lang["kv_apinum"], code(num)),
            (lang["kv_phs"], code(phs)),
            (lang["kv_haskey"], lang["val_yes"] if url_has_key(url) else lang["val_no"]),
            (lang["kv_isdefault"], lang["val_yes"] if is_default else lang["val_no"]),
        ])
        + rich_note(lang["addapi_note_default" if is_default else "addapi_note_notdefault"])
    )
    return body, ""


def addapi_unchanged(lang: dict, num: str):
    return rich_note(lang["addapi_unchanged"].format(esc(num))), ""


def addapi_duplicate(lang: dict, num: str, token: str):
    return h(lang["addapi_dup_title"]) + rich_note(lang["addapi_dup_note"].format(esc(num))), kb.api_confirm_kb(token, lang)


def addapi_cancelled(lang: dict):
    return rich_note(lang["addapi_cancelled"]), ""


# ── /autolikeapilist (OWNER ONLY — the only place full URLs are shown) ───────
def apilist(lang: dict, apis: list, default_num):
    if not apis:
        return h(lang["apl_empty_title"]) + lang["apl_empty_note"], kb.api_list_kb([], None, lang)
    body = h(lang["apl_title"]) + sep()
    for a in apis:
        is_def = a.num == default_num
        body += (
            f"<p><b>{SYM_OK if is_def else SYM_LINE} {esc(lang['apl_api'].format(a.num))}</b></p>"
            f"<p>{lang['kv_apiurl']}: {code(a.url)}</p>"
            f"<p>{lang['kv_status']}: <b>{lang['st_active'] if a.enabled else lang['st_disabled']}</b></p>"
            f"<p>{lang['kv_default']}: <b>{lang['val_yes'] if is_def else lang['val_no']}</b></p>"
            + sep()
        )
    selected = lang["apl_selected"].format(esc(default_num)) if default_num else lang["apl_none"]
    body += (
        h(lang["apl_default_title"], level=4)
        + f"<p><b>{selected}</b></p>"
        + sep()
        + f"<p>{lang['apl_total'].format(len(apis))}</p>"
    )
    return body, kb.api_list_kb([(a.num, a.enabled) for a in apis], default_num, lang)


# ── /autolike (owner) and its notifications ──────────────────────────────────
def autolike_usage(lang: dict):
    return (
        h(lang["al_usage_title"])
        + lang["al_usage_note"]
        + rich_kv_table([
            (lang["kv_usage"], code("/autolike <region> <uid> <target_likes> [user_id]")),
            (lang["kv_example"], code("/autolike ind 1234567890 100 123456789")),
            (lang["kv_example"], code("/autolike ind 1234567890 100")),
        ]),
        "",
    )


def _assigned(lang: dict, job: dict) -> str:
    return code(job["assigned_to"]) if job.get("assigned_to") else esc(lang["val_none"])


def autolike_saved(lang: dict, job: dict, created: bool, notes: str = ""):
    body = (
        h(lang["al_added_title" if created else "al_updated_title"])
        + sep()
        + _line(lang["lf_uid"], esc(job["uid"]))
        + _line(lang["lf_region"], esc(job["region"]))
        + _line(lang["al_target"], esc(job["target"]))
        + _line(lang["al_assigned"], _assigned(lang, job))
        + _line(lang["al_position"], esc(job["position"]))
        + _line(lang["al_time"], esc(pretty_time(job["time"])))
        + _line(lang["al_added_by"], esc(job["added_by"]))
        + sep()
        + lang["al_footer"]
        + notes
    )
    return body, ""


def autolike_notify_assigned(lang: dict, job: dict):
    return (
        h(lang["al_noti_added_title"])
        + sep()
        + _line(lang["lf_uid"], esc(job["uid"]))
        + _line(lang["lf_region"], esc(job["region"]))
        + _line(lang["al_target"], esc(job["target"]))
        + _line(lang["al_time"], esc(pretty_time(job["time"])))
        + sep()
        + _line(lang["lf_status"], lang["al_st_active"], SYM_OK)
        + lang["al_noti_added_note"]
    )


def autolike_notify_delivered(lang: dict, job: dict, result, status: str):
    state = lang["al_st_success"] if status == "success" else lang["al_st_partial"]
    return (
        h(lang["al_noti_done_title"])
        + sep()
        + _line(lang["lf_uid"], esc(job["uid"]))
        + _line(lang["lf_region"], esc(job["region"]))
        + _line(lang["al_target"], esc(job["target"]))
        + _line(lang["lf_before"], esc(result.likes_before))
        + _line(lang["lf_given"], esc(result.likes_added))
        + _line(lang["lf_current"], esc(result.likes_after))
        + sep()
        + _line(lang["lf_status"], state, SYM_OK)
    )


def autolike_notice(lang: dict, ok: bool, reason: str | None = None, invalid_id: str | None = None) -> str:
    """The line appended to the owner's setup response about the assigned user."""
    if invalid_id is not None:
        return rich_note(lang["al_invalid_user"].format(esc(invalid_id)[:30]))
    if ok:
        return rich_note(lang["al_notified_ok"])
    return rich_note(lang["al_notify_failed"].format(lang["al_reasons"].get(reason or "other", lang["al_reasons"]["other"])))


# ── /broadcast ───────────────────────────────────────────────────────────────
def broadcast_usage(lang: dict):
    return h(lang["bc_usage_title"]) + lang["bc_usage_note"], ""


def broadcast_progress(lang: dict, done: int, total: int):
    return h(lang["bc_start"].format(total), level=3) + f"<p>{lang['bc_progress'].format(done, total)}</p>", ""


def broadcast_summary(lang: dict, total: int, sent: int, blocked: int, failed: int, seconds: float):
    return (
        h(lang["bc_done_title"])
        + rich_kv_table([
            (lang["bc_total"], fmt_int(total)),
            (lang["bc_sent"], fmt_int(sent)),
            (lang["bc_blocked"], fmt_int(blocked)),
            (lang["bc_failed"], fmt_int(failed)),
            (lang["bc_time"], code(human_duration(seconds))),
        ]),
        "",
    )
