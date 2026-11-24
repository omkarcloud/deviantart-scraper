"""Reference resolvers, link builders and the choice tables for /deviantart/*.

ONE param per input: `deviation` accepts a deviation id OR any deviantart.com
deviation link; `username` a member's name OR a profile link; `tag` a tag
OR a tag link; `folder` a folder id OR a folder link. Resolvers raise
ValueError with a user-facing message (RefField turns it into a 400).

Identifier shapes (www.deviantart.com, 2026-11-21):
  * deviation  a number (1235476545), the end of every deviation link:
               /<username>/art/<title>-<id>, and the same with /journal/,
               /status-update/, /tier/ or /poll/ for the other kinds;
               /deviation/<id> and /view/<id> redirect to the full link;
               the short link fav.me/d<the id in base 36> (dkfkjsx is
               1235476545); old links carry the name as a host
               (<username>.deviantart.com/art/<title>-<id>).
  * username   letters, digits and hyphens, case-insensitive (the site
               answers SANDARA as sandara); www.deviantart.com/<username>
               is the profile, with /gallery, /favourites, /posts, /about
               under it.
  * tag        one word, no spaces (dragon, digitalart, digital_art);
               www.deviantart.com/tag/<tag>.
  * folder     a number; www.deviantart.com/<username>/gallery/<id>/<name>
               or /favourites/<id>/<name>. `all` is everything (the default)
               and `scraps` the gallery's Scraps folder.
"""
import base64
import json
import re
from urllib.parse import quote, unquote, urlparse

SITE = "https://www.deviantart.com"
HOST = "deviantart.com"
SHORT_HOST = "fav.me"

DEVIATION_ID_RE = re.compile(r"^[0-9]{1,12}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,29}$")
TAG_RE = re.compile(r"^[^\W]{1,60}$", re.UNICODE)       # word characters: letters, digits, underscore
FOLDER_ID_RE = re.compile(r"^[0-9]{1,12}$")

# The path word of a deviation link -> the `type` the site's own page sends for it.
KINDS = {"art": "art", "journal": "journal", "status-update": "status-update", "tier": "tier", "poll": "poll"}
_DEVIATION_PATH_RE = re.compile(r"^/([^/]+)/(art|journal|status-update|tier|poll)/(?:.*-)?([0-9]{1,12})/?$")
_BARE_PATH_RE = re.compile(r"^/(?:deviation|view)/([0-9]{1,12})/?$")
_OLD_PATH_RE = re.compile(r"^/(art|journal|status-update|tier|poll)/(?:.*-)?([0-9]{1,12})/?$")
_FOLDER_PATH_RE = re.compile(r"^/[^/]+/(gallery|favourites)/([0-9]{1,12})(?:/.*)?$")
_FOLDER_WORD_RE = re.compile(r"^/[^/]+/(gallery|favourites)/(all|scraps)/?$")

# First path segments of the site that are not members.
RESERVED = frozenset((
    "about", "account", "api", "checkout", "core-membership", "daily-deviations", "dailychallenges", "deviation",
    "developers", "download", "dreamup", "forum", "global", "groups", "join", "morelikethis", "notifications",
    "popular", "search", "settings", "shop", "studio", "submit", "tag", "topic", "users", "view", "watch",
    "www", "backend", "sta", "st", "a", "comments", "messages", "chat", "posts", "newest",
))

ALL_FOLDER = "all"
SCRAPS_FOLDER = "scraps"

# public sort value -> the site's `order` token
TAG_SORTS = {"recommended": None, "most_recent": "most-recent"}
GALLERY_SORTS = {"newest": "newest", "oldest": "oldest", "relevance": "personalized"}
COMMENT_SORTS = {"newest": "newest", "oldest": "oldest"}
FOLDER_TYPES = {"gallery": "gallery", "favourites": "collection"}

# Sites where a member's "website" is really a page on someone else's platform. The contact details on such a page are
# the platform's own: ArtStation's, Behance's and Patreon's X / Instagram / Facebook accounts, hipolink's support
# address (read 2026-11-23). So the link counts as one of the member's social links, and `website` holds their own
# site alone. Not listed, because the page is the member's: a domain of their own, a site builder (name.carrd.co,
# name.wixsite.com, name.blogspot.com) and linktr.ee, whose pages answered the member's own email and no Linktree account.
PLATFORMS = {
    # social networks
    "facebook.com": "facebook", "fb.com": "facebook", "fb.me": "facebook", "instagram.com": "instagram",
    "twitter.com": "twitter", "x.com": "x", "threads.net": "threads", "threads.com": "threads", "bsky.app": "bluesky",
    "tiktok.com": "tiktok", "pinterest.com": "pinterest", "linkedin.com": "linkedin", "reddit.com": "reddit",
    "vk.com": "vk", "weibo.com": "weibo", "discord.com": "discord", "discord.gg": "discord", "t.me": "telegram",
    "telegram.me": "telegram", "myspace.com": "myspace", "plus.google.com": "google_plus",
    # video, streams and music
    "youtube.com": "youtube", "youtu.be": "youtube", "twitch.tv": "twitch", "vimeo.com": "vimeo",
    "picarto.tv": "picarto", "soundcloud.com": "soundcloud",
    # art, writing and code communities
    "artstation.com": "artstation", "behance.net": "behance", "dribbble.com": "dribbble",
    "deviantart.com": "deviantart", "sta.sh": "deviantart", "pixiv.net": "pixiv", "cara.app": "cara",
    "furaffinity.net": "furaffinity", "newgrounds.com": "newgrounds", "toyhou.se": "toyhouse", "flickr.com": "flickr",
    "500px.com": "500px", "tumblr.com": "tumblr", "webtoons.com": "webtoons", "tapas.io": "tapas",
    "wattpad.com": "wattpad", "github.com": "github",
    # memberships, shops and commission boards
    "patreon.com": "patreon", "ko-fi.com": "ko-fi", "buymeacoffee.com": "buymeacoffee", "fanbox.cc": "fanbox",
    "subscribestar.com": "subscribestar", "gumroad.com": "gumroad", "etsy.com": "etsy", "redbubble.com": "redbubble",
    "society6.com": "society6", "teepublic.com": "teepublic", "zazzle.com": "zazzle", "inprnt.com": "inprnt",
    "vgen.co": "vgen",
    # a link page whose crawl answers the platform's accounts
    "hipolink.me": "hipolink", "hipolink.net": "hipolink",
}
# On these a member's subdomain is a portfolio of their own (jkdesign.artstation.com answered its owner's email and no
# ArtStation account, 2026-11-23); every other subdomain of a platform is still the platform (m.facebook.com).
OWN_SUBDOMAINS = frozenset(("artstation.com",))

_DEVIATION_HELP = ("Must be a deviation id (1235476545) or a deviantart.com deviation link "
                   "(https://www.deviantart.com/damonwildfire/art/Dragon-Space-Rift-sold-1235476545).")
_USER_HELP = "Must be a DeviantArt username (sandara) or a profile link (https://www.deviantart.com/sandara)."
_TAG_HELP = "Must be one tag without spaces (dragon, digitalart) or a tag link (https://www.deviantart.com/tag/dragon)."
_FOLDER_HELP = ("Must be a folder id (10727768), `all`, or a folder link "
                "(https://www.deviantart.com/sandara/gallery/10727768/tutorials).")


def _link_parts(value):
    """(host, path) of a deviantart.com / fav.me link, None when the value is
    not a link at all; a link to another site raises ValueError."""
    lowered = value.lower()
    if not lowered.startswith(("http://", "https://", "//")):
        first = lowered.split("/", 1)[0]
        if not (first == SHORT_HOST or first == HOST or first.endswith("." + HOST)):
            return None
        value = "https://" + value
    elif value.startswith("//"):
        value = "https:" + value
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if not (host == SHORT_HOST or host == HOST or host.endswith("." + HOST)):
        raise ValueError("Must be a deviantart.com link.")
    return host, unquote(parsed.path or "/")


def _subdomain_user(host):
    """sandara.deviantart.com -> sandara; the site's own hosts -> None."""
    label = host[:-len("." + HOST)] if host.endswith("." + HOST) else ""
    return label if label and label not in RESERVED and USERNAME_RE.match(label) else None


def short_id(code):
    """The id inside a fav.me code: d<the id in base 36> (dkfkjsx -> 1235476545). None for anything else."""
    code = (code or "").strip().lower()
    if not re.match(r"^d[0-9a-z]{1,8}$", code):
        return None
    return str(int(code[1:], 36))


def resolve_deviation(value):
    """Deviation id or link -> {"id", "username", "kind"}: the id always, the
    member's name (lower case) and the kind of link when the link shows them
    (a bare id, /deviation/<id> and a fav.me link do not)."""
    value = (value or "").strip()
    parts = _link_parts(value)
    if parts is None:
        if DEVIATION_ID_RE.match(value):
            return {"id": str(int(value)), "username": None, "kind": None}
        raise ValueError(_DEVIATION_HELP)
    host, path = parts
    if host == SHORT_HOST:
        found = short_id(path.strip("/"))
        if found:
            return {"id": found, "username": None, "kind": None}
        raise ValueError(_DEVIATION_HELP)
    match = _DEVIATION_PATH_RE.match(path)
    if match and match.group(1).lower() not in RESERVED and USERNAME_RE.match(match.group(1)):
        return {"id": str(int(match.group(3))), "username": match.group(1).lower(), "kind": KINDS[match.group(2)]}
    match = _BARE_PATH_RE.match(path)
    if match:
        return {"id": str(int(match.group(1))), "username": None, "kind": None}
    owner = _subdomain_user(host)
    match = _OLD_PATH_RE.match(path)
    if owner and match:
        return {"id": str(int(match.group(2))), "username": owner.lower(), "kind": KINDS[match.group(1)]}
    raise ValueError(_DEVIATION_HELP)


def resolve_user(value):
    """Username or profile link (any page under the profile) -> the name, lower case."""
    value = (value or "").strip()
    parts = _link_parts(value)
    if parts is None:
        name = value[1:] if value.startswith("@") else value
        if USERNAME_RE.match(name) and name.lower() not in RESERVED:
            return name.lower()
        raise ValueError(_USER_HELP)
    host, path = parts
    owner = _subdomain_user(host)
    if owner:
        return owner.lower()
    if host == SHORT_HOST:
        raise ValueError(_USER_HELP)
    first = path.strip("/").split("/", 1)[0]
    if first and first.lower() not in RESERVED and USERNAME_RE.match(first):
        return first.lower()
    raise ValueError(_USER_HELP)


def resolve_tag(value):
    """Tag or tag link -> the tag as the site keys it (lower case, no '#')."""
    value = (value or "").strip()
    parts = _link_parts(value)
    if parts is not None:
        host, path = parts
        match = re.match(r"^/tag/([^/]+)/?$", path)
        if not match:
            raise ValueError(_TAG_HELP)
        value = match.group(1)
    tag = value.lstrip("#").strip().lower()
    if not TAG_RE.match(tag):
        raise ValueError(_TAG_HELP)
    return tag


def resolve_folder(value):
    """Folder id, `all`, `scraps` or a folder link -> "all" / "scraps" / the id."""
    value = (value or "").strip()
    parts = _link_parts(value)
    if parts is not None:
        host, path = parts
        match = _FOLDER_PATH_RE.match(path)
        if match:
            return str(int(match.group(2)))
        match = _FOLDER_WORD_RE.match(path.lower())
        if match:
            return match.group(2)
        raise ValueError(_FOLDER_HELP)
    lowered = value.lower()
    if lowered in (ALL_FOLDER, SCRAPS_FOLDER):
        return lowered
    if FOLDER_ID_RE.match(value):
        return str(int(value))
    raise ValueError(_FOLDER_HELP)


def link_parts(link):
    """A deviation's own link, as the site wrote it -> (username, kind), or
    (None, None) when it is not one."""
    try:
        ref = resolve_deviation(link or "")
    except ValueError:
        return None, None
    return ref["username"], ref["kind"]


def link_host(link):
    """The lower-case host of a link, without its `www.`; '' for junk."""
    try:
        host = urlparse(link if "://" in link else "https://" + link).hostname or ""
    except (TypeError, ValueError):
        return ""
    host = host.lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def platform_of(link):
    """The platform a link is a page of ("artstation", "patreon", "instagram");
    None for anything else: a member's own domain, a site builder, their own
    portfolio on a platform's subdomain, junk."""
    labels = link_host(link or "").split(".")
    for start in range(len(labels) - 1):
        domain = ".".join(labels[start:])
        if domain in PLATFORMS:
            return None if start and domain in OWN_SUBDOMAINS else PLATFORMS[domain]
    return None


def same_page(one, other):
    """True for two links to one page, whatever their scheme, `www.`, case or trailing slash."""
    def page(link):
        try:
            path = urlparse(link if "://" in link else "https://" + link).path
        except (TypeError, ValueError):
            return link
        return link_host(link), path.rstrip("/").lower()
    return page(one) == page(other)


def offset_cursor(offset):
    """The cursor the site's list calls page with: base64 of
    {"offset": N, "vespa_content_group": 0}, without padding."""
    raw = json.dumps({"offset": int(offset), "vespa_content_group": 0}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("ascii")).decode("ascii").rstrip("=")


def user_link(username):
    return f"{SITE}/{quote(str(username).lower())}" if username else None


def tag_link(tag):
    return f"{SITE}/tag/{quote(str(tag))}" if tag else None


def deviation_link(deviation_id):
    """The link that redirects to a deviation's own page."""
    return f"{SITE}/deviation/{deviation_id}" if deviation_id else None
