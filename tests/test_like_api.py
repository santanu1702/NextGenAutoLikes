import asyncio
import logging

import pytest

import config
from core import like_api
from core.like_api import (ApiBadResponse, ApiHTTPError, ApiTimeout, ApiUnreachable, ApiUrlError,
                           build_request_url, parse_response, validate_api_url)
from tests.helpers import SECRET, player, start_mock

A = "https://x.vercel.app/like?uid={uid}&server_name={server}"
B = A + "&key=SANTANU"
C = "https://x.vercel.app/like?uid={uid}&region={region}"
D = C + "&key=SANTANU"


# ── URL formats A–D, placeholders, safety ────────────────────────────────────
@pytest.mark.parametrize("tpl,expected", [
    (A, "https://x.vercel.app/like?uid=14160011100&server_name=IND"),
    (B, "https://x.vercel.app/like?uid=14160011100&server_name=IND&key=SANTANU"),
    (C, "https://x.vercel.app/like?uid=14160011100&region=IND"),
    (D, "https://x.vercel.app/like?uid=14160011100&region=IND&key=SANTANU"),
])
def test_all_four_url_formats_validate_and_build(tpl, expected):
    assert validate_api_url(tpl) == tpl
    assert build_request_url(tpl, "14160011100", "IND") == expected


def test_server_and_region_are_the_same_value_and_existing_params_preserved():
    tpl = "https://x.io/api/{uid}/like?lang=en&server_name={server}&r={region}&key=a%2Bb%26c&x=1+2&empty="
    out = build_request_url(tpl, "14160011100", "BD")
    assert out == "https://x.io/api/14160011100/like?lang=en&server_name=BD&r=BD&key=a%2Bb%26c&x=1+2&empty="
    assert out.count("key=") == 1                      # nothing appended / duplicated


@pytest.mark.parametrize("url,code", [
    ("ftp://a.io/l?uid={uid}&region={region}", "scheme"),
    ("https://a.io/l?region={region}", "no_uid"),
    ("https://a.io/l?uid={uid}", "no_region"),
    ("https://a.io/l?uid={uid}&region={reg}", "placeholder"),
    ("http://127.0.0.1/l?uid={uid}&region={region}", "private_host"),
    ("http://localhost:8000/l?uid={uid}&region={region}", "private_host"),
    ("http://192.168.1.5/l?uid={uid}&region={region}", "private_host"),
    ("https://a.io/l?uid={uid} &region={region}", "whitespace"),
    ("https://user:pw@a.io/l?uid={uid}&region={region}", "userinfo"),
    ("https://{uid}.io/l?region={region}", "host"),
    ("not a url", "whitespace"),
    ("", "length"),
])
def test_invalid_urls_rejected(url, code):
    with pytest.raises(ApiUrlError) as e:
        validate_api_url(url)
    assert e.value.code == code


# ── response parsing ─────────────────────────────────────────────────────────
def test_parse_success_zero_and_case_insensitive_keys():
    r = parse_response(player(100, 8533, 8633))
    assert (r.outcome, r.nickname, r.level, r.region, r.uid, r.likes_before, r.likes_after, r.likes_added) == \
           ("success", "ZEXXY⁰³³⁶²", "3", "IND", "14160011100", 8533, 8633, 100)
    z = parse_response(player(0, 8633, 8633))
    assert z.outcome == "no_likes" and z.likes_added == 0
    lower = {k.lower(): v for k, v in player(5, 1, 6).items()}
    assert parse_response(lower).likes_added == 5


@pytest.mark.parametrize("bad", [
    [], "x", {}, {"error": "nope"},
    {k: v for k, v in player(1, 1, 2).items() if k != "LikesafterCommand"},
    {k: v for k, v in player(1, 1, 2).items() if k != "LikesGivenByAPI"},
    {**player(1, 1, 2), "LikesGivenByAPI": "many"},
    {**player(1, 1, 2), "LikesGivenByAPI": -1},
    {**player(1, 1, 2), "LikesbeforeCommand": None},
])
def test_incomplete_or_invalid_replies_are_errors_not_fabricated_results(bad):
    with pytest.raises(ApiBadResponse):
        parse_response(bad)


# ── HTTP client against the mock provider ────────────────────────────────────
@pytest.fixture
async def mock():
    runner, port, seen = await start_mock()
    await like_api.close()
    old = like_api.HTTP_TIMEOUT
    like_api.HTTP_TIMEOUT = 0.6
    yield f"http://127.0.0.1:{port}/like", seen
    like_api.HTTP_TIMEOUT = old
    await like_api.close(); await runner.cleanup()


async def test_client_all_formats_hit_provider_with_exact_query(mock):
    base, seen = mock
    for tpl in ("?uid={uid}&server_name={server}", "?uid={uid}&server_name={server}&key=SANTANU",
                "?uid={uid}&region={region}", "?uid={uid}&region={region}&key=SANTANU"):
        r = await like_api.send_like(base + tpl, "14160011100", "IND")
        assert r.outcome == "success" and r.likes_added == 100 and r.likes_after == 8633
    assert [s["raw"] for s in seen] == [
        "uid=14160011100&server_name=IND", "uid=14160011100&server_name=IND&key=SANTANU",
        "uid=14160011100&region=IND", "uid=14160011100&region=IND&key=SANTANU"]


async def test_client_zero_likes_and_failures(mock, caplog):
    base, seen = mock
    tpl = base + "?uid={uid}&region={region}&key=" + SECRET
    caplog.set_level(logging.DEBUG)
    assert (await like_api.send_like(tpl, "14160011101", "IND")).outcome == "no_likes"
    with pytest.raises(ApiHTTPError): await like_api.send_like(tpl, "14160011102", "IND")
    with pytest.raises(ApiBadResponse): await like_api.send_like(tpl, "14160011103", "IND")     # not JSON
    with pytest.raises(ApiBadResponse): await like_api.send_like(tpl, "14160011104", "IND")     # wrong fields
    with pytest.raises(ApiTimeout): await like_api.send_like(tpl, "14160011105", "IND")
    like_api.CONNECT_RETRIES, old = 0, like_api.CONNECT_RETRIES
    try:
        with pytest.raises(ApiUnreachable):
            await like_api.send_like("http://127.0.0.1:1/like?uid={uid}&region={region}&key=" + SECRET, "1", "IND")
    finally:
        like_api.CONNECT_RETRIES = old
    # everything EXCEPT the mock server's own access log (it runs inside this test process)
    ours = " ".join(r.getMessage() for r in caplog.records if not r.name.startswith("aiohttp.access"))
    assert SECRET not in ours and "127.0.0.1" not in ours                    # URL/key never logged


# ── regression: "unreadable reply" ───────────────────────────────────────────
import json as _json
from aiohttp import web as _web
from core.like_api import ApiBadFormat, ApiBadJson, ApiEmptyResponse


async def _serve(handler):
    app = _web.Application(); app.router.add_get("/like", handler)
    runner = _web.AppRunner(app); await runner.setup()
    site = _web.TCPSite(runner, "127.0.0.1", 0); await site.start()
    return runner, f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/like?uid={{uid}}&region={{region}}&key=" + SECRET


@pytest.fixture
async def serve():
    runners = []

    async def make(handler):
        r, url = await _serve(handler); runners.append(r); return url
    await like_api.close()
    yield make
    await like_api.close()
    for r in runners: await r.cleanup()


async def test_reply_that_arrives_in_several_chunks_is_read_completely(serve):
    body = _json.dumps(player(100, 8533, 8633)).encode()

    async def chunked(request):
        r = _web.StreamResponse(); r.content_type = "application/json"; await r.prepare(request)
        for i in range(0, len(body), 25):               # many small pieces with pauses, like a serverless host
            await r.write(body[i:i + 25]); await asyncio.sleep(0.05)
        await r.write_eof(); return r
    res = await like_api.send_like(await serve(chunked), "14160011100", "IND")
    assert (res.outcome, res.likes_added, res.likes_after) == ("success", 100, 8633)


async def test_wrong_content_type_bom_and_whitespace_are_fine(serve):
    body = b"\xef\xbb\xbf  " + _json.dumps(player(0, 5, 5)).encode() + b"\n\n"
    async def h(request): return _web.Response(body=body, content_type="text/html")
    res = await like_api.send_like(await serve(h), "14160011100", "IND")
    assert res.outcome == "no_likes" and res.likes_added == 0               # zero is a real value, not "missing"


@pytest.mark.parametrize("payload,exc", [
    (b"", ApiEmptyResponse), (b"   \n ", ApiEmptyResponse),
    (b"<html>502 Bad Gateway</html>", ApiBadJson), (b'{"LikesGivenByAPI": 1,', ApiBadJson),
    (b"null", ApiBadFormat), (b'"just a string"', ApiBadFormat), (b"12345", ApiBadFormat), (b"[]", ApiBadFormat),
    (b'{"error": "uid not found"}', ApiBadFormat), (b'{"LikesGivenByAPI": "lots", "LikesafterCommand": 1, "LikesbeforeCommand": 1}', ApiBadFormat),
])
async def test_bad_replies_become_specific_api_errors_never_crashes(serve, payload, exc):
    async def h(request): return _web.Response(body=payload, content_type="application/json")
    with pytest.raises(exc):
        await like_api.send_like(await serve(h), "14160011100", "IND")


async def test_http_error_carries_status_code(serve):
    async def h(request): return _web.Response(status=502, text="bad gateway")
    with pytest.raises(ApiHTTPError) as e:
        await like_api.send_like(await serve(h), "14160011100", "IND")
    assert e.value.status == 502


@pytest.mark.parametrize("data,given", [
    ([player(5, 1, 6)], 5),                                                       # list root
    ({"status": True, "data": player(7, 1, 8)}, 7),                               # nested under data
    ({"result": [player(9, 1, 10)]}, 9),
    ({"likes_given_by_api": 3, "likes_after_command": 13, "likes_before_command": 10, "player_nickname": "N"}, 3),   # snake_case
    ({"LikesGivenByAPI": "12", "LikesafterCommand": "1,012", "LikesbeforeCommand": 1000}, 12),                       # numeric strings
    ({"LikesGivenByAPI": 0.0, "LikesafterCommand": 1, "LikesbeforeCommand": 1}, 0),
])
def test_tolerant_parsing(data, given):
    r = parse_response(data)
    assert r.likes_added == given and r.outcome == ("success" if given else "no_likes")


def test_missing_player_details_show_a_dash_not_an_error():
    r = parse_response({"LikesGivenByAPI": 4, "LikesafterCommand": 14, "LikesbeforeCommand": 10})
    assert (r.nickname, r.level, r.region, r.uid) == ("—", "—", "—", "—") and r.likes_added == 4


async def test_placeholders_replaced_everywhere_including_path_and_repeats(mock):
    base, seen = mock
    tpl = base + "?uid={uid}&a={uid}&server_name={server}&region={region}&key=" + SECRET
    await like_api.send_like(tpl, "14160011100", "ind".upper())
    assert seen[-1]["raw"] == f"uid=14160011100&a=14160011100&server_name=IND&region=IND&key={SECRET}"


def test_log_redaction_removes_api_keys():
    tpl = "https://x.io/l?uid={uid}&key=SANTANU&token=a+b%2Bc&region={region}"
    out = like_api.redact("echo SANTANU and a+b%2Bc and SANTANU", tpl)
    assert "SANTANU" not in out and "a+b%2Bc" not in out and out.count("***") == 3


async def test_sanitized_logs_contain_shape_but_no_key_or_body_values(serve, caplog):
    async def h(request): return _web.json_response({"error": "bad key SANTANU", "extra": 1})
    caplog.set_level("DEBUG", logger="FFLike.api")
    with pytest.raises(ApiBadFormat):
        await like_api.send_like(await serve(h), "14160011100", "IND")
    text = " ".join(r.getMessage() for r in caplog.records if r.name == "FFLike.api")
    assert "keys=error,extra" in text and "http=200" in text                  # useful…
    assert SECRET not in text and "127.0.0.1" not in text                      # …and safe
