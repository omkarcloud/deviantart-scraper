"""Offline tests for the DeviantArt transport: what goes out with the csrf
token, how the site's refusals map to the error taxonomy, the 429 pause,
and that one token serves every call."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from deviantart import fetch  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def raw(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return f.read()


class _Resp:
    def __init__(self, status=200, text='{"ok": true}', headers=None, cookies=None):
        self.status_code, self.text, self.headers, self.cookies = status, text, headers or {}, cookies or {}

    def json(self):
        return json.loads(self.text)


class _Jar(dict):
    pass


class _Session:
    """Answers from a queue (the last answer repeats) and records what was sent."""

    def __init__(self, *answers):
        self.answers, self.calls, self.cookies = list(answers), [], _Jar()

    def get(self, url, params=None, headers=None, timeout=None, allow_redirects=True):
        self.calls.append({"url": url, "params": params, "headers": headers, "allow_redirects": allow_redirects})
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        pass


@pytest.fixture
def site(monkeypatch):
    """A fake token page: every earn is a new pair; `site.earned` lists the exits it was asked on."""
    class Site:
        earned = []
        fail_on = ()

    def earn(exit):
        Site.earned.append(exit)
        if exit in Site.fail_on:
            raise fetch.DeviantartBlocked("HTTP 403 on the token page")
        return fetch.Token(f"token-{len(Site.earned)}", f"cookie-{len(Site.earned)}", exit=exit)

    Site.earned, Site.fail_on = [], ()
    monkeypatch.setattr(fetch, "_earn", earn)
    monkeypatch.setattr(config, "MAX_RETRIES", 3)
    monkeypatch.setattr(config, "RETRY_BACKOFF", 0)
    monkeypatch.setattr(config, "DEVIANTART_BUSY_RETRIES", 3)
    monkeypatch.setattr(config, "DEVIANTART_BUSY_PAUSE", 0)
    monkeypatch.setattr(config, "DEVIANTART_TOKEN_EXIT", "direct")
    monkeypatch.setattr(config, "DEVIANTART_EXIT", "residential")
    fetch._tokens.reset()
    yield Site
    fetch._tokens.reset()


def _use(monkeypatch, *answers):
    sess = _Session(*answers)
    dropped = []
    monkeypatch.setattr(fetch, "_session", lambda: sess)
    monkeypatch.setattr(fetch, "_drop_session", lambda: dropped.append(1))
    sess.dropped = dropped
    return sess


# ---- what goes out -------------------------------------------------------------------

def test_one_token_serves_every_call_and_goes_out_as_the_page_sends_it(site, monkeypatch):
    sess = _use(monkeypatch, _Resp())
    fetch.fetch_search("red dragon", 3)
    fetch.fetch_profile("sandara")
    assert site.earned == ["direct"]                                   # the token page opens from the server's own IP
    call = sess.calls[0]
    assert call["url"] == "https://www.deviantart.com/_puppy/dabrowse/search/all"
    assert call["params"] == {"q": "red dragon", "page": "3", "csrf_token": "token-1", "da_minor_version": "20230710"}
    headers = call["headers"]
    assert headers["cookie"] == "userinfo=cookie-1" and headers["accept"] == "application/json, text/plain, */*"
    assert headers["sec-fetch-site"] == "same-origin" and headers["referer"] == "https://www.deviantart.com/"
    assert not {"user-agent", "accept-language", "sec-ch-ua"} & set(headers)      # the session's own
    assert sess.calls[1]["params"]["csrf_token"] == "token-1"


def test_list_calls_page_with_the_sites_offset_cursor(site, monkeypatch):
    sess = _use(monkeypatch, _Resp())
    fetch.fetch_tag("dragon", "most-recent", 2)
    fetch.fetch_tag("dragon")
    fetch.fetch_daily("2026-11-01")
    fetch.fetch_similar(104472399, "sandara", 3)
    fetch.fetch_popular()
    tag, plain, daily, similar, popular = (c["params"] for c in sess.calls)
    assert sess.calls[0]["url"].endswith("/_puppy/dabrowse/networkbar/tag/deviations")
    assert tag["tag"] == "dragon" and tag["order"] == "most-recent"
    assert tag["cursor"] == "eyJvZmZzZXQiOjI0LCJ2ZXNwYV9jb250ZW50X2dyb3VwIjowfQ"            # offset 24
    assert "order" not in plain                                        # the recommended order is the absent param
    assert daily["date"] == "2026-11-01" and sess.calls[2]["url"].endswith("/dd/deviations")
    assert similar["deviationid"] == "104472399" and similar["username"] == "sandara"
    assert similar["cursor"] == fetch.offset_cursor(48)
    assert sess.calls[4]["url"].endswith("/rfy/deviations") and set(popular) == {"cursor", "csrf_token", "da_minor_version"}


def test_deviation_comments_gallery_params(site, monkeypatch):
    sess = _use(monkeypatch, _Resp())
    fetch.fetch_deviation(1235476545, "damonwildfire", "art")
    fetch.fetch_deviation(1411998703, "pearwood")
    fetch.fetch_comments(104472399, "oldest", "897228017+")
    fetch.fetch_gallery("sandara", "gallery", "all", "oldest", 3)
    fetch.fetch_gallery("sandara", "gallery", "scraps")
    fetch.fetch_gallery("sandara", "collection", "1500958")
    fetch.fetch_gallery_search("sandara", "dragon", 2)
    fetch.fetch_folders("sandara", "collection", 25)
    fetch.fetch_user_info("jjcanvas")
    p = [c["params"] for c in sess.calls]
    assert {k: p[0][k] for k in ("deviationid", "username", "type", "include_session")} == {
        "deviationid": "1235476545", "username": "damonwildfire", "type": "art", "include_session": "false"}
    assert "expand" not in p[0]                                        # the related rows are 200 KB nobody reads
    assert p[1]["type"] == "art"
    assert {k: p[2][k] for k in ("typeid", "itemid", "order", "limit", "cursor")} == {
        "typeid": "1", "itemid": "104472399", "order": "oldest", "limit": "50", "cursor": "897228017+"}
    assert p[3]["all_folder"] == "true" and p[3]["order"] == "oldest" and p[3]["offset"] == "120" and p[3]["limit"] == "60"
    assert p[4]["scraps_folder"] == "true" and "all_folder" not in p[4] and p[4]["order"] == "default"
    assert p[5]["folderid"] == "1500958" and p[5]["type"] == "collection"
    assert p[6]["q"] == "dragon" and p[6]["offset"] == "60" and sess.calls[6]["url"].endswith("/gallection/search")
    assert p[7]["offset"] == "25" and p[7]["with_subfolders"] == "true"
    assert p[8]["expand"] == "user.profile"


# ---- the site's refusals -------------------------------------------------------------

@pytest.mark.parametrize("fixture,call", [
    ("error_deviation_unknown.json", lambda: fetch.fetch_deviation(99999999999, "sandara")),
    ("error_deviation_wrong_user.json", lambda: fetch.fetch_deviation(1235476545, "sandara")),
    ("error_profile_unknown.json", lambda: fetch.fetch_profile("zqxjkvwpyy83")),
    ("error_gallery_unknown_user.json", lambda: fetch.fetch_gallery("zqxjkvwpyy83")),
    ("error_tag_not_found.json", lambda: fetch.fetch_tag("digital art")),
    ("error_similar_unknown.json", lambda: fetch.fetch_similar(99999999999, "sandara")),
])
def test_unknown_records_are_not_found_and_never_retried(site, monkeypatch, fixture, call):
    sess = _use(monkeypatch, _Resp(400, raw(fixture)))
    with pytest.raises(fetch.DeviantartNotFound) as e:
        call()
    assert "not found" in str(e.value) and len(sess.calls) == 1 and not sess.dropped


def test_a_refused_param_is_a_bad_request(site, monkeypatch):
    body = '{"error":"invalid_request","errorDescription":"Request field validation failed.","errorDetails":{"q":"q is required"},"status":"error"}'
    sess = _use(monkeypatch, _Resp(400, body))
    with pytest.raises(fetch.DeviantartBadRequest) as e:
        fetch.fetch_search("", 1)
    assert "q is required" in str(e.value) and len(sess.calls) == 1


def test_a_refused_token_is_earned_again_once_for_everyone(site, monkeypatch):
    sess = _use(monkeypatch, _Resp(400, raw("error_csrf_invalid.json")), _Resp(200, '{"deviations": []}'))
    assert fetch.fetch_search("dragon") == {"deviations": []}
    assert [c["params"]["csrf_token"] for c in sess.calls] == ["token-1", "token-2"]
    assert site.earned == ["direct", "direct"]
    fetch.fetch_search("dragon")
    assert len(site.earned) == 2                                       # the new pair is kept


def test_the_token_page_falls_back_to_the_data_exit(site, monkeypatch):
    site.fail_on = ("direct",)
    sess = _use(monkeypatch, _Resp())
    fetch.fetch_search("dragon")
    assert site.earned == ["direct", "residential"] and sess.calls[0]["params"]["csrf_token"] == "token-2"
    site.fail_on = ("direct", "residential")
    fetch._tokens.reset()
    with pytest.raises(fetch.DeviantartBlocked):
        fetch.fetch_search("dragon")


def test_the_block_page_is_retried_on_a_fresh_exit_then_surfaces(site, monkeypatch):
    sess = _use(monkeypatch, _Resp(403, raw("blocked_cloudfront.html")))
    with pytest.raises(fetch.DeviantartBlocked):
        fetch.fetch_tag("dragon")
    assert len(sess.calls) == 3 and len(sess.dropped) == 3
    sess = _use(monkeypatch, _Resp(403, raw("blocked_cloudfront.html")), _Resp(200, '{"deviations": [1]}'))
    assert fetch.fetch_tag("dragon") == {"deviations": [1]}
    sess = _use(monkeypatch, _Resp(200, raw("blocked_cloudfront.html")))
    with pytest.raises(fetch.DeviantartBlocked):                       # HTML where JSON was expected
        fetch.fetch_tag("dragon")


def test_rate_limited_asks_again_on_the_same_session(site, monkeypatch):
    limited = _Resp(429, raw("error_rate_limited.json"))
    sess = _use(monkeypatch, limited, limited, _Resp(200, '{"deviations": [1]}'))
    assert fetch.fetch_tag("dragon") == {"deviations": [1]}
    assert len(sess.calls) == 3 and not sess.dropped                   # the exit is not the reason: it is kept
    sess = _use(monkeypatch, limited)
    with pytest.raises(fetch.DeviantartBusy) as e:
        fetch.fetch_tag("dragon")
    assert len(sess.calls) == 3 and e.value.retry_after >= 1 and "rate limiting" in str(e.value)


def test_server_errors_and_transport_errors_are_retried(site, monkeypatch):
    sess = _use(monkeypatch, _Resp(500, raw("error_user_info_unknown.json")))
    with pytest.raises(fetch.DeviantartUpstreamError):
        fetch.fetch_user_info("zqxjkvwpyy83")
    assert len(sess.calls) == 3
    sess = _use(monkeypatch, RuntimeError("connection reset"), _Resp(200, '{"owner": {}}'))
    assert fetch.fetch_profile("sandara") == {"owner": {}}


def test_folders_of_an_unknown_member_are_not_found_at_once(site, monkeypatch):
    # the folder call answers an unknown name with HTTP 500; the one-row gallery call says "User not found."
    sess = _use(monkeypatch, _Resp(500, raw("error_user_info_unknown.json")), _Resp(400, raw("error_gallery_unknown_user.json")))
    with pytest.raises(fetch.DeviantartNotFound):
        fetch.fetch_folders("zqxjkvwpyy83")
    assert [c["url"].rsplit("/", 1)[1] for c in sess.calls] == ["folders", "contents"] and sess.calls[1]["params"]["limit"] == "1"
    # a member who exists: the 500 is the site's own trouble, retried and surfaced
    sess = _use(monkeypatch, _Resp(500, raw("error_user_info_unknown.json")), _Resp(200, '{"results": []}'),
                _Resp(500, raw("error_user_info_unknown.json")), _Resp(200, '{"results": []}'),
                _Resp(500, raw("error_user_info_unknown.json")), _Resp(200, '{"results": []}'))
    with pytest.raises(fetch.DeviantartUpstreamError):
        fetch.fetch_folders("sandara")
    assert len(sess.calls) == 6


# ---- the id redirect -----------------------------------------------------------------

def test_deviation_link_reads_the_redirect(site, monkeypatch):
    link = "https://www.deviantart.com/damonwildfire/art/Dragon-Space-Rift-%28sold%29-1235476545"
    sess = _use(monkeypatch, _Resp(301, "", {"location": link}))
    assert fetch.fetch_deviation_link(1235476545) == link
    call = sess.calls[0]
    assert call["url"] == "https://www.deviantart.com/deviation/1235476545" and call["allow_redirects"] is False
    assert call["headers"]["sec-fetch-dest"] == "document" and "cookie" not in call["headers"]
    assert site.earned == []                                           # no token needed
    sess = _use(monkeypatch, _Resp(404, ""))
    with pytest.raises(fetch.DeviantartNotFound):
        fetch.fetch_deviation_link(99999999999)
    assert len(sess.calls) == 1
    sess = _use(monkeypatch, _Resp(403, raw("blocked_cloudfront.html")))
    with pytest.raises(fetch.DeviantartBlocked):
        fetch.fetch_deviation_link(1235476545)
    assert len(sess.calls) == 3


def test_token_of_reads_the_page():
    assert fetch.token_of("<script>window.__CSRF_TOKEN__ = 'abc.def.ghi';</script>") == "abc.def.ghi"
    assert fetch.token_of("<html></html>") is None and fetch.token_of(None) is None
