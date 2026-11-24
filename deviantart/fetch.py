"""DeviantArt transport: plain curl_cffi with browser-impersonated TLS on the
web app's own JSON backend, https://www.deviantart.com/_puppy/<app>/<path>.
No browser, no login: everything here is what a signed-out visitor's page
reads.

A signed-out page is server-rendered (its data sits in
window.__INITIAL_STATE__), and the same data comes as JSON from /_puppy/
once a call carries two things ANY page GET hands out: the `userinfo`
cookie and the page's window.__CSRF_TOKEN__ (sent as `csrf_token`; the
site's scripts also add da_minor_version=20230710). The pair is not tied to
an address (2026-11-21: one pair answered from 20 different exits and from
the pod) and was still honoured 60 minutes after it was earned, so ONE pair
is kept for every thread in an identity_pool.Pool and earned again when it
is DEVIANTART_TOKEN_MAX_AGE old or the site answers `csrf: invalid`.

Exits (pod probes 2026-11-21, notes/config/deviantart.md):
  * the token page (/join, 562 KB, the lightest page that carries a token)
    opens from the pod's own IP: config.DEVIANTART_TOKEN_EXIT
  * every data path (/_puppy/ JSON, /deviation/<id>) is refused there with
    CloudFront's 403 "Request blocked" page, on the gateway exit and on
    about half of the datacenter addresses; a residential exit passes:
    config.DEVIANTART_EXIT. One exit per thread session; a refusal drops
    the session, so the retry rides a fresh exit.

Upstream surfaces (all GET, all JSON unless said):

  SEARCH      dabrowse/search/all?q&page            24 rows, `estTotal`; page
              417 is the last (10,008 rows), a page past it answers
              {"errorCode": 1} with no rows; no result: {"errorCode": 3}
  TAG         dabrowse/networkbar/tag/deviations?tag&order&cursor
  DAILY       dabrowse/networkbar/dd/deviations?date&cursor
  SIMILAR     dabrowse/networkbar/mlt/deviations?deviationid&username&cursor
  POPULAR     dabrowse/networkbar/rfy/deviations?cursor   (the home feed)
              these four page with a cursor: base64 of
              {"offset": N, "vespa_content_group": 0}; 24 rows, `hasMore`
  DEVIATION   dadeviation/init?deviationid&username&type&include_session=false
              needs the id AND its member's name; `type` is the link's kind
              (art, journal, status-update, tier), art serves the others too
  REDIRECT    GET /deviation/<id> answers 301 to the deviation's own link
              (the member's name and the kind), 404 for an unknown id
  COMMENTS    dashared/comments/thread?typeid=1&itemid&order&limit&cursor
              50 a page at most (51 and more answers 10)
  PROFILE     dauserprofile/init/about?username
  USER INFO   dashared/user/info?username&expand=user.profile   (the names
              of a member's artist level and specialty)
  GALLERY     dashared/gallection/contents?username&type&order&offset&limit
              + all_folder=true | folderid | scraps_folder=true; type
              gallery or collection (favourites); 60 a page at most
  GALLERY SEARCH   dashared/gallection/search?username&type=gallery&q&offset&limit
  FOLDERS     dashared/gallection/folders?username&type&offset&limit&with_subfolders=true
              (an unknown name answers HTTP 500 "Internal Server Error." here)

The list calls behind tags, daily, popular and the gallery search answer
HTTP 429 {"error": "rate_limited"} now and then, whatever the exit and the
token (2026-11-23: 27 of 64 calls at two a second, 1 of 10 at one every
4 s, up to five in a row; the keyword search, deviations, comments and
profiles never did). It is the site shedding load, so the same session
asks again after a pause (config.DEVIANTART_BUSY_RETRIES / _BUSY_PAUSE)
and the exit is kept.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  DeviantartUpstreamError  transport failure / 5xx / a refused token   retryable
  DeviantartBlocked        403 / a block page where JSON was expected  retryable
  DeviantartBusy           429 on every try of a call                  503 + Retry-After
  DeviantartBadRequest     the site refused a param                    never retried
  DeviantartNotFound       unknown deviation / member / tag / folder   never retried
"""
import os
import re
import sys
import threading
import time

# Allow direct execution (python deviantart/fetch.py): flat imports resolve
# like under the server. Idempotent when imported normally.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import egress
import identity_pool
from deviantart.refs import SITE, offset_cursor
from scraper_errors import BadRequest, Blocked, NotFound, Unavailable, UpstreamError
from scraper_utils import retry, sessions

API = SITE + "/_puppy/"
TOKEN_PAGE = SITE + "/join"       # 562 KB: the lightest page that carries a token (2026-11-21)
IMPERSONATE = "chrome"
TIMEOUT = 30
TOKEN_TIMEOUT = 40
MINOR_VERSION = "20230710"        # da_minor_version, as the site's scripts send it (index bundle, 2026-11-21)
COOKIE = "userinfo"

BROWSE_PAGE_SIZE = 24             # search, tag, daily, similar, popular: fixed by the site
SEARCH_LAST_PAGE = 417            # 10,008 rows: page 418 answers no rows
GALLERY_PAGE_SIZE = 60            # the most gallection/contents and /search serve (61 and more answers 10)
COMMENTS_PAGE_SIZE = 50           # the most comments/thread serves (51 and more answers 10)
FOLDERS_PAGE_SIZE = 25            # what the site's own folder list asks for

COMMENT_TYPE_DEVIATION = "1"      # typeid of a deviation's thread (4 is a profile's)

# A page load, as the browser sent it (samples/pages/*.request.json).
PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,"
               "image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "priority": "u=0, i",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}
# A /_puppy/ call, as the page's own script sent it (samples/calls/p13-01-www_poll_state.request.json).
API_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "priority": "u=1, i",
    "referer": SITE + "/",
    "sec-ch-prefers-color-scheme": "light",
    "sec-ch-viewport-height": "900",
    "sec-ch-viewport-width": "1366",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

_TOKEN_RE = re.compile(r"window\.__CSRF_TOKEN__\s*=\s*'([^']+)'")
_NOT_FOUND_RE = re.compile(r"not[ _]found|unknown user/deviationid", re.I)


class DeviantartUpstreamError(UpstreamError):
    """Transport failure, 5xx or a token the site no longer honours — retryable."""


class DeviantartBlocked(DeviantartUpstreamError, Blocked):
    """403 / 429 or a block page where JSON was expected — retryable on a fresh exit."""


class DeviantartBusy(Unavailable):
    """The site answered 429 "rate_limited" on every try of this call: it sheds
    load on its list calls whoever asks. 503 with Retry-After."""

    def __init__(self, message, retry_after):
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))


class DeviantartBadRequest(BadRequest):
    """The site refused a param — never retried."""


class DeviantartNotFound(NotFound):
    """Deviation / member / tag / folder does not exist — never retried."""


# ---- sessions ----------------------------------------------------------------------
# One session per request thread on the exit config.DEVIANTART_EXIT names; the
# thread-local holds the session only. The cookie goes out as an explicit
# header and the jar is emptied before every call, so a session never mixes
# the pool's pair with a cookie an answer set.
_local = threading.local()


def _session():
    return sessions.thread_session(_local, lambda: egress.exit_session(config.DEVIANTART_EXIT, impersonate=IMPERSONATE))


def _drop_session():
    """Close the thread's session so the retry rides a fresh exit."""
    sessions.drop(_local)


def _retrying(fn):
    """Run fn() under the shared retry policy (DeviantartUpstreamError only;
    NotFound / BadRequest surface at once)."""
    return retry.run(fn, config, DeviantartUpstreamError, lambda e: _drop_session())


# ---- the token pool ----------------------------------------------------------------

class Token(identity_pool.Identity):
    """One csrf token (`value`) with the `userinfo` cookie it was handed out with."""

    def __init__(self, token, cookie, exit=None):
        super().__init__(token, exit=exit)
        self.cookie = cookie


def token_of(html):
    """The csrf token a page carries, or None."""
    match = _TOKEN_RE.search(html or "")
    return match.group(1) if match else None


def _earn(exit):
    """One page GET on a session of its own -> Token; a refusal or a page
    without a token raises."""
    sess = egress.exit_session(exit, impersonate=IMPERSONATE)
    try:
        try:
            resp = sess.get(TOKEN_PAGE, headers=PAGE_HEADERS, timeout=TOKEN_TIMEOUT)
        except Exception as e:
            raise DeviantartUpstreamError(f"token page failed: {type(e).__name__}: {e}")
        if resp.status_code in (401, 403, 429):
            raise DeviantartBlocked(f"HTTP {resp.status_code} on the token page")
        if resp.status_code != 200:
            raise DeviantartUpstreamError(f"HTTP {resp.status_code} on the token page")
        token = token_of(resp.text)
        cookie = resp.cookies.get(COOKIE) or sess.cookies.get(COOKIE)
        if not token or not cookie:
            raise DeviantartBlocked("the token page came without a csrf token or its cookie")
        return Token(token, cookie, exit=exit)
    finally:
        sessions.close_quietly(sess)


def _mint(key, hint):
    """The pool's mint function: the token page on DEVIANTART_TOKEN_EXIT,
    and on the data exit when that one is refused."""
    exits = []
    for exit in (config.DEVIANTART_TOKEN_EXIT, config.DEVIANTART_EXIT):
        if exit not in exits:
            exits.append(exit)
    started, last = time.monotonic(), None
    for exit in exits:
        try:
            token = _earn(exit)
        except DeviantartUpstreamError as e:
            last = e
            continue
        print(f"deviantart: csrf token earned in {time.monotonic() - started:.1f}s")
        return token
    raise last


_tokens = identity_pool.Pool("deviantart", _mint, max_age=lambda: config.DEVIANTART_TOKEN_MAX_AGE, mint_wait=TOKEN_TIMEOUT * 2)


def _token():
    return _tokens.get()


def _refused(token):
    """The site answered `csrf: invalid` for this pair: one new pair for every thread."""
    _tokens.retire(token)


# ---- requests ----------------------------------------------------------------------

class _RateLimited(Exception):
    """One 429 answer: asked again on the same session after a pause (_get)."""


def _error_text(body):
    """The site's own words for a refused call."""
    if not isinstance(body, dict):
        return ""
    text = str(body.get("errorDescription") or body.get("error") or "").strip()
    details = body.get("errorDetails")
    if isinstance(details, dict) and details and "redirectUrl" not in details:
        text = (text + " " + "; ".join(f"{k}: {v}" for k, v in details.items())).strip()
    return text[:300]


def _classify(resp, token, label):
    """The decoded JSON of a 200; anything else as the site's error."""
    status = resp.status_code
    if status == 429:
        raise _RateLimited(label)
    if status in (401, 403):
        raise DeviantartBlocked(f"HTTP {status} on {label}")
    try:
        body = resp.json()
    except Exception:
        if status == 200:
            raise DeviantartBlocked(f"non-JSON answer on {label}: {(resp.text or '')[:120]!r}")
        raise DeviantartUpstreamError(f"HTTP {status} on {label}")
    if status == 200:
        if not isinstance(body, dict):
            raise DeviantartUpstreamError(f"unexpected payload on {label}: {str(body)[:120]}")
        return body
    if status != 400 or not isinstance(body, dict):
        raise DeviantartUpstreamError(f"HTTP {status} on {label}: {_error_text(body)}".rstrip(": "))
    details = body.get("errorDetails") if isinstance(body.get("errorDetails"), dict) else {}
    code, text = body.get("errorCode"), _error_text(body)
    if "csrf" in details:
        _refused(token)
        raise DeviantartUpstreamError(f"csrf token refused on {label} ({details.get('csrf')})")
    if code in (301, 302, 404) or _NOT_FOUND_RE.search(text):
        # 301 / 302: the page behind the call redirects away (home, /join), which is how the
        # site answers a record a visitor cannot open
        raise DeviantartNotFound(f"{label} not found")
    raise DeviantartBadRequest(text or f"HTTP 400 on {label}")


def _get(path, params, label, on_server_error=None):
    """One /_puppy/ call -> its decoded JSON. `on_server_error`: called when
    the site answers 5xx, before the retry, for a call that answers an
    unknown record that way (it raises DeviantartNotFound, or returns)."""
    def once():
        tries = max(1, int(config.DEVIANTART_BUSY_RETRIES))
        for attempt in range(1, tries + 1):
            try:
                return send()
            except _RateLimited:
                if attempt == tries:
                    raise DeviantartBusy(f"deviantart.com is rate limiting {label} right now (HTTP 429 on {tries} tries); "
                                         "retry in a few seconds", config.DEVIANTART_BUSY_PAUSE * tries)
                time.sleep(config.DEVIANTART_BUSY_PAUSE * attempt)

    def send():
        token = _token()
        sess = _session()
        try:
            sess.cookies.clear()
        except Exception:
            pass
        query = {k: v for k, v in params.items() if v is not None}
        query.update(csrf_token=token.value, da_minor_version=MINOR_VERSION)
        headers = dict(API_HEADERS)
        headers["cookie"] = f"{COOKIE}={token.cookie}"
        try:
            resp = sess.get(API + path, params=query, headers=headers, timeout=TIMEOUT)
        except Exception as e:
            raise DeviantartUpstreamError(f"request failed: {type(e).__name__}: {e}")
        if resp.status_code >= 500 and on_server_error is not None:
            on_server_error()
        return _classify(resp, token, label)
    return _retrying(once)


# ---- the surfaces ------------------------------------------------------------------

def fetch_search(query, page=1):
    """One page (24 rows) of the keyword search."""
    return _get("dabrowse/search/all", {"q": query, "page": str(page)}, f"search {query!r}")


def _browse(endpoint, params, page, label):
    params = dict(params)
    params["cursor"] = offset_cursor((page - 1) * BROWSE_PAGE_SIZE)
    return _get(f"dabrowse/networkbar/{endpoint}", params, label)


def fetch_tag(tag, order=None, page=1):
    """One page of a tag's deviations; order None (recommended) or "most-recent"."""
    return _browse("tag/deviations", {"tag": tag, "order": order}, page, f"tag {tag}")


def fetch_daily(date=None, page=1):
    """One page of the daily deviations: the newest picks, or one day's (YYYY-MM-DD)."""
    return _browse("dd/deviations", {"date": date}, page, "daily deviations")


def fetch_similar(deviation_id, username, page=1):
    """One page of "more like this" for a deviation (the site wants its member's name too)."""
    return _browse("mlt/deviations", {"deviationid": str(deviation_id), "username": username}, page,
                   f"deviation {deviation_id}")


def fetch_popular(page=1):
    """One page of the home feed a signed-out visitor is shown (28 rows in all)."""
    return _browse("rfy/deviations", {}, page, "popular deviations")


def fetch_deviation(deviation_id, username, kind=None):
    """A deviation in full (dadeviation/init, without the related rows)."""
    params = {"deviationid": str(deviation_id), "username": username, "type": kind or "art",
              "include_session": "false"}
    return _get("dadeviation/init", params, f"deviation {deviation_id}")


def fetch_deviation_link(deviation_id):
    """The deviation's own link, from the site's /deviation/<id> redirect.
    DeviantartNotFound for an id the site does not know."""
    label = f"deviation {deviation_id}"

    def once():
        sess = _session()
        try:
            resp = sess.get(f"{SITE}/deviation/{deviation_id}", headers=PAGE_HEADERS, timeout=TIMEOUT,
                            allow_redirects=False)
        except Exception as e:
            raise DeviantartUpstreamError(f"request failed: {type(e).__name__}: {e}")
        status = resp.status_code
        if status == 404:
            raise DeviantartNotFound(f"{label} not found")
        if status in (401, 403, 429):
            raise DeviantartBlocked(f"HTTP {status} on {label}")
        location = resp.headers.get("location") or ""
        if status in (301, 302, 303, 307, 308) and location:
            return location if location.startswith("http") else SITE + location
        raise DeviantartUpstreamError(f"HTTP {status} on {label}: no redirect")
    return _retrying(once)


def fetch_comments(deviation_id, order="newest", cursor=None):
    """One page (50) of a deviation's comments; replies come in the same list."""
    params = {"typeid": COMMENT_TYPE_DEVIATION, "itemid": str(deviation_id), "order": order, "maxdepth": "7",
              "limit": str(COMMENTS_PAGE_SIZE), "cursor": cursor}
    return _get("dashared/comments/thread", params, f"comments of deviation {deviation_id}")


def fetch_profile(username):
    """A member's (or a group's) About page data."""
    return _get("dauserprofile/init/about", {"username": username}, f"user {username}")


def fetch_user_info(username):
    """The short profile: the names of the artist level and specialty."""
    return _get("dashared/user/info", {"username": username, "expand": "user.profile"}, f"user {username}")


def fetch_gallery(username, kind="gallery", folder="all", order=None, page=1):
    """One page (60) of a member's gallery (`kind` "gallery") or favourites
    ("collection"): everything, the Scraps folder, or one folder by id."""
    params = {"username": username, "type": kind, "order": order or "default",
              "offset": str((page - 1) * GALLERY_PAGE_SIZE), "limit": str(GALLERY_PAGE_SIZE)}
    if folder == "all":
        params["all_folder"] = "true"
    elif folder == "scraps":
        params["scraps_folder"] = "true"
    else:
        params["folderid"] = str(folder)
    return _get("dashared/gallection/contents", params, f"user {username}")


def fetch_gallery_search(username, query, page=1):
    """One page (60) of a keyword search inside a member's gallery."""
    params = {"username": username, "type": "gallery", "q": query,
              "offset": str((page - 1) * GALLERY_PAGE_SIZE), "limit": str(GALLERY_PAGE_SIZE)}
    return _get("dashared/gallection/search", params, f"user {username}")


def check_user(username):
    """DeviantartNotFound for a name the site does not know; nothing for one it
    does. The cheapest call that tells: one gallery row (the site answers an
    unknown name with 97 bytes)."""
    params = {"username": username, "type": "gallery", "order": "default", "offset": "0", "limit": "1",
              "all_folder": "true"}
    _get("dashared/gallection/contents", params, f"user {username}")


def fetch_folders(username, kind="gallery", offset=0):
    """A member's gallery or favourites folders (with their subfolders). The
    site answers an unknown name with HTTP 500 here, so a 500 asks whether
    the member exists before it is retried."""
    params = {"username": username, "type": kind, "offset": str(offset), "limit": str(FOLDERS_PAGE_SIZE),
              "with_subfolders": "true"}
    return _get("dashared/gallection/folders", params, f"user {username}", lambda: check_user(username))
