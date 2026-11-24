"""Raw /_puppy/ JSON -> clean dicts for every /deviantart/* endpoint. Pure
functions, no I/O.

Fixtures (deviantart/fixtures/, captured 2026-11-21 from
www.deviantart.com as a signed-out visitor):
  search_dragon.json, search_dragon_page_3.json, search_no_result.json,
  search_past_end.json                      dabrowse/search/all
  tag_dragon.json, tag_dragon_most_recent.json, tag_unknown.json,
  tag_past_end.json                         dabrowse/networkbar/tag/deviations
  daily.json, daily_2026_11_01.json         dabrowse/networkbar/dd/deviations
  similar_104472399.json                    dabrowse/networkbar/mlt/deviations
  popular.json                              dabrowse/networkbar/rfy/deviations
  deviation_<kind>_<id>.json                dadeviation/init, one per kind of
                                            record (image, ai, downloadable,
                                            film, journal, literature, mature,
                                            multi image, premium folder,
                                            purchasable, status, tier)
  comments_104472399.json, comments_104472399_page_2.json,
  comments_with_replies.json, comments_none.json   dashared/comments/thread
  profile_sandara.json, profile_jjcanvas.json, profile_sparse.json,
  profile_group.json, profile_platform_website.json  dauserprofile/init/about
  user_info_jjcanvas.json                   dashared/user/info
  gallery_sandara.json, gallery_sandara_folder.json, gallery_empty.json,
  gallery_past_end.json, gallery_unknown_folder.json,
  gallery_search_dragon.json, gallery_search_no_result.json,
  favourites_sandara.json                   dashared/gallection/contents, /search
  folders_gallery.json, folders_favourites.json    dashared/gallection/folders
  error_*.json                              the site's refusals (fetch tests)

Conventions: snake_case, `link` for links, ISO dates in UTC, text as plain
text (the site stores it as HTML or as a document tree), null for what a
record does not have. A mature deviation keeps its row, flagged
`is_mature`, with `image` null: a signed-out visitor is shown a blurred
tile (config.DEVIANTART_MATURE_IMAGE_LINKS).
"""
import json
import re
from datetime import date, datetime

from deviantart import refs
from scraper_utils.dates import iso_utc
from scraper_utils.text import html_to_text, multiline
from scraper_utils.values import as_dict, as_list, g, num
from scraper_utils.values import to_int_round as to_int

_EMAIL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_IFRAME_SRC_RE = re.compile(r"src=['\"]([^'\"]+)['\"]")
_BLANK_LINES_RE = re.compile(r"\n{3,}")
# The day of an EXIF date as the site writes it: "Jun 7, 2011, 1:45:04 PM", "Nov 23, 2026 2:11:51 PM +00:00".
_EXIF_DAY_RE = re.compile(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})\b")

# The renditions an `image` block names, best first.
_FULL = ("fullview", "preview")
_PREVIEW = ("preview", "fullview")
_THUMBNAIL = ("300W", "250T", "200H", "150")
_FOLDER_TYPES = {"gallery": "gallery", "collection": "favourites"}     # the site's word -> the API's


# ---- text ----------------------------------------------------------------------------

def _tidy(text):
    """Trim every line, drop runs of blank lines; '' -> None."""
    if not text:
        return None
    lines = [" ".join(line.replace("\xa0", " ").split()) for line in str(text).split("\n")]
    out = _BLANK_LINES_RE.sub("\n\n", "\n".join(lines)).strip()
    return out or None


def _doc_text(node, out):
    """Walk a document tree (the site's editor format) into text pieces."""
    if isinstance(node, list):
        for child in node:
            _doc_text(child, out)
        return
    if not isinstance(node, dict):
        return
    kind, attrs = node.get("type"), as_dict(node.get("attrs"))
    if kind == "text":
        out.append(str(node.get("text") or ""))
    elif kind == "hardBreak":
        out.append("\n")
    elif kind == "horizontalRule":
        out.append("\n---\n")
    elif kind == "da-mention":
        name = g(attrs, "user", "username")
        if name:
            out.append(f"@{name}")
    elif kind == "da-emote":
        out.append(str(attrs.get("data-emote") or ""))
    elif kind == "da-deviation":
        link = g(attrs, "deviation", "url") or attrs.get("link")
        if link:
            out.append(f"\n{link}\n")
    elif kind == "listItem":
        out.append("\n- ")
        _doc_text(node.get("content"), out)
        out.append("\n")
    elif kind in ("paragraph", "heading", "blockquote", "da-poll-question", "da-poll-answer"):
        out.append("\n")
        _doc_text(node.get("content"), out)
        out.append("\n")
    else:
        _doc_text(node.get("content"), out)


def rich_text(value):
    """The site's text object {"excerpt", "html": {"type", "markup"}} -> plain
    text. `type` "writer" is HTML, "tiptap" a document tree inside a JSON
    string; the excerpt (cut near 1,000 characters, empty for old posts) is
    only the fallback."""
    value = as_dict(value)
    html = as_dict(value.get("html"))
    markup = html.get("markup")
    text = None
    if isinstance(markup, str) and markup.strip():
        if html.get("type") == "tiptap" or markup.lstrip().startswith("{"):
            try:
                document = as_dict(json.loads(markup)).get("document")
            except ValueError:
                document = None
                if html.get("type") != "tiptap":       # HTML that begins with a brace, not a document tree
                    text = _tidy(html_to_text(markup))
            if document is not None:
                pieces = []
                _doc_text(document, pieces)
                text = _tidy("".join(pieces).replace("\n- \n", "\n- "))
        else:
            text = _tidy(html_to_text(markup))
    return text or _tidy(multiline(value.get("excerpt")))


def emails_in(text):
    """The email addresses written in a text, in order, repeats dropped."""
    found = []
    for match in _EMAIL_RE.findall(text or ""):
        email = match.rstrip(".").lower()
        if email not in found:
            found.append(email)
    return found


# ---- small pieces --------------------------------------------------------------------

def _id(value):
    number = to_int(value)
    return number if number and number > 0 else None


def _count(value):
    number = to_int(value)
    return number if number is not None and number >= 0 else None


def _text(value):
    return _tidy(multiline(value)) if isinstance(value, str) else None


def parse_user(raw):
    """A member as the lists carry one: identity, and the profile line when the
    list has it (search and tag rows do, gallery rows do not). Gender, age and
    the join date are left to users/details, where the profile page shows them."""
    raw = as_dict(raw)
    if not raw.get("username"):
        return None
    profile, stats = as_dict(raw.get("profile")), as_dict(raw.get("stats"))
    level, specialty = profile.get("artistLevel"), profile.get("artistSpeciality")
    return {
        "id": _id(raw.get("userId")),
        "username": raw.get("username"),
        "link": refs.user_link(raw.get("username")),
        "avatar_link": None if raw.get("usericonDefault") else _text(raw.get("usericon")),
        "type": _text(raw.get("type")),
        "is_group": bool(raw.get("isGroup")),
        "tagline": _text(profile.get("tagline")),
        "artist_level": None if level in (None, "None") else _text(level),
        "artist_specialty": None if specialty in (None, "None") else _text(specialty),
        "watchers_count": _count(stats.get("watchers")),
    }


def _rendition(media, names):
    """(link, width, height) of the first of `names` the media has."""
    media = as_dict(media)
    base = media.get("baseUri")
    if not base:
        return None, None, None
    tokens = as_list(media.get("token"))
    for wanted in names:
        for kind in as_list(media.get("types")):
            if not isinstance(kind, dict) or kind.get("t") != wanted:
                continue
            path = kind.get("c")
            link = base + path.replace("<prettyName>", str(media.get("prettyName") or "")) if path else base
            index = kind.get("r")
            if isinstance(index, int) and 0 <= index < len(tokens):
                link += "?token=" + tokens[index]
            return link, to_int(kind.get("w")), to_int(kind.get("h"))
    return None, None, None


def parse_image(media):
    """The picture of a deviation: the full view, a preview and a thumbnail.
    None for a record without one (a journal, a status update, literature)."""
    link, width, height = _rendition(media, _FULL)
    if not link:
        return None
    return {
        "link": link,
        "width": width,
        "height": height,
        "preview_link": _rendition(media, _PREVIEW)[0],
        "thumbnail_link": _rendition(media, _THUMBNAIL)[0],
    }


def parse_videos(media):
    """The video files of a film, smallest first."""
    out = []
    for kind in as_list(as_dict(media).get("types")):
        if isinstance(kind, dict) and kind.get("t") == "video" and kind.get("b"):
            out.append({
                "quality": _text(kind.get("q")),
                "link": kind.get("b"),
                "width": to_int(kind.get("w")),
                "height": to_int(kind.get("h")),
                "duration_seconds": to_int(kind.get("d")),
                "size_bytes": to_int(kind.get("f")),
            })
    return out


def _price(pcp):
    """A paid download: dollars, the site's points, copies sold."""
    pcp = as_dict(pcp)
    if not pcp:
        return None
    return {
        "amount": num(pcp.get("downloadDollarPriceDecimal")),
        "currency": "USD",
        "points": to_int(pcp.get("downloadPrice")),
        "sales_count": _count(pcp.get("salesCount")),
    }


def _stats(raw, extended=None):
    stats, more = as_dict(raw), as_dict(extended)
    return {
        "views": _count(stats.get("views")),
        "favourites": _count(stats.get("favourites")),
        "comments": _count(stats.get("comments")),
        "downloads": _count(stats.get("downloads")),
        "private_collections": _count(stats.get("privatelyCollected")),
        "groups": _count(more.get("groups")),       # its `today` and `shares` are 1 and 0 on every deviation: left out
    }


def _premium_folder(raw):
    raw = as_dict(raw)
    if not raw:
        return None
    return {
        "id": _id(raw.get("galleryId")),
        "name": _text(raw.get("galleryName")),
        "link": _text(raw.get("galleryUrl")),
        "access": _text(raw.get("type")),        # watchers / paid: who may open it
    }


def _daily(raw):
    raw = as_dict(raw)
    if not raw:
        return None
    giver = parse_user(raw.get("giver"))
    return {
        "date": (iso_utc(raw.get("time")) or "")[:10] or None,
        "note": _tidy(html_to_text(raw.get("body"))) if raw.get("body") else None,
        "featured_by": {k: giver[k] for k in ("id", "username", "link")} if giver else None,
    }


def parse_deviation_row(raw, mature_links=False):
    """One deviation as every list carries it."""
    raw = as_dict(raw)
    deviation_id = _id(raw.get("deviationId"))
    if not deviation_id:
        return None
    blocked = bool(raw.get("isBlocked")) and not mature_links
    license_name = _text(raw.get("license"))
    return {
        "id": deviation_id,
        "title": _text(raw.get("title")),
        "link": _text(raw.get("url")),
        "short_link": _text(raw.get("shortUrl")),
        "type": _text(raw.get("type")),
        "file_type": _text(raw.get("filetype")),
        "published_at": iso_utc(raw.get("publishedTime")),
        "excerpt": _text(g(raw, "textContent", "excerpt")),
        "image": None if blocked else parse_image(raw.get("media")),
        "is_mature": bool(raw.get("isMature")),
        "mature_level": _text(raw.get("matureLevel")),
        "is_ai_generated": bool(raw.get("isAiGenerated")),
        "is_ai_use_disallowed": bool(raw.get("isAiUseDisallowed")),
        "is_video": bool(raw.get("isVideo")),
        "is_gif": bool(raw.get("isGif")),
        "is_multi_image": bool(raw.get("isMultiMedia")),
        "is_downloadable": bool(raw.get("isDownloadable")),
        "is_purchasable": bool(raw.get("isPurchasable")),
        "is_adoptable": bool(raw.get("isAdoptable")),
        "has_merch": bool(raw.get("hasMerch")),
        "is_commentable": bool(raw.get("isCommentable")),
        "is_daily_deviation": bool(raw.get("isDailyDeviation")),
        "license": None if license_name in (None, "none") else license_name,
        "on_sale_as": [str(v) for v in as_list(raw.get("onSaleAs")) if v] or None,
        "price": _price(raw.get("pcp")),
        "premium_folder": _premium_folder(raw.get("premiumFolderData")),
        "daily_deviation": _daily(raw.get("dailyDeviation")),
        "stats": {k: v for k, v in _stats(raw.get("stats")).items() if k != "groups"},
        "author": parse_user(raw.get("author")),
    }


def parse_rows(raw_rows, mature_links=False):
    rows = (parse_deviation_row(row, mature_links) for row in as_list(raw_rows))
    return [row for row in rows if row]


# ---- lists ---------------------------------------------------------------------------

def parse_browse(raw, mature_links=False):
    """A dabrowse answer (search, tag, daily, similar, popular) ->
    (rows, has_next, total): `total` is the search's estimate, None for the
    lists that publish none. An answer with no `deviations` (no result, a
    page past the end) is an empty page."""
    raw = as_dict(raw)
    rows = parse_rows(raw.get("deviations"), mature_links)
    total = _count(raw.get("estTotal")) if "estTotal" in raw else None
    return rows, bool(raw.get("hasMore")) and bool(rows), total


def parse_folder(raw):
    """A gallery / favourites folder."""
    raw = as_dict(raw)
    folder_id = to_int(raw.get("folderId"))
    if folder_id is None:
        return None
    thumb = raw.get("thumb")
    return {
        "id": folder_id if folder_id > 0 else None,      # -1 is "All", a list of its own
        "name": _text(raw.get("name")),
        "type": _FOLDER_TYPES.get(raw.get("type"), _text(raw.get("type"))),
        "kind": _text(raw.get("specialType")),           # featured / all / scraps, None for a member's own folder
        "description": rich_text(raw.get("richDescription")),
        "items_count": _count(raw.get("totalItemCount") if raw.get("totalItemCount") is not None else raw.get("size")),
        "parent_id": _id(raw.get("parentId")),
        "has_subfolders": bool(raw.get("hasSubfolders")),
        "premium": _premium_folder(raw.get("premiumFolderData")),
        "thumbnail_link": (parse_image(as_dict(thumb).get("media")) or {}).get("thumbnail_link")
        if isinstance(thumb, dict) and not thumb.get("isBlocked") else None,
        "subfolders": [f for f in (parse_folder(s) for s in as_list(raw.get("subfolders"))) if f] or None,
    }


def parse_gallery(raw, mature_links=False):
    """A gallection answer -> (rows, has_next, total, folder): `folder` is
    the folder the rows are from (None in a search, and for a folder id the
    member does not have)."""
    raw = as_dict(raw)
    rows = parse_rows(raw.get("results"), mature_links)
    total = raw.get("estimatedTotal") if "estimatedTotal" in raw else raw.get("estTotal")
    folder = parse_folder(raw.get("gallection")) if raw.get("gallection") else None
    return rows, bool(raw.get("hasMore")), _count(total), folder


def parse_folders(raw):
    """A folders answer -> (folders, next offset or None)."""
    raw = as_dict(raw)
    folders = [f for f in (parse_folder(row) for row in as_list(raw.get("results"))) if f]
    return folders, to_int(raw.get("nextOffset")) if raw.get("hasMore") else None


# ---- deviation -----------------------------------------------------------------------

def _file(raw):
    raw = as_dict(raw)
    if not raw:
        return None
    return {
        "type": _text(raw.get("type")),
        "width": to_int(raw.get("width")),
        "height": to_int(raw.get("height")),
        "size_bytes": to_int(raw.get("filesize")),
    }


def _named_tags(raw):
    return [name for name in (_text(as_dict(tag).get("name")) for tag in as_list(raw)) if name]


def _extra_images(raw, blocked):
    out = []
    for item in as_list(raw):
        item = as_dict(item)
        image = None if blocked else parse_image(item.get("media"))
        out.append({
            "position": to_int(item.get("position")),
            "file_name": _text(item.get("filename")),
            "file_type": _text(item.get("type")),
            "width": to_int(item.get("width")),
            "height": to_int(item.get("height")),
            "size_bytes": to_int(item.get("filesize")),
            "caption": rich_text(item.get("caption")),
            "link": (image or {}).get("link"),
        })
    return out or None


def _badges(raw):
    out = []
    for badge in as_list(raw):
        badge = as_dict(badge)
        if badge.get("title") or badge.get("name"):
            out.append({
                "name": _text(badge.get("title")) or _text(badge.get("name")),
                "description": _text(badge.get("description")),
                "count": _count(badge.get("stackCount")),
                "image_link": _text(g(badge, "assets", "normal")) or _text(g(badge, "images", 0, "imageUrl")),
            })
    return out


def _tier(raw):
    raw = as_dict(raw)
    if not raw:
        return None
    return {
        "state": _text(raw.get("state")),
        "price": {"amount": num(raw.get("dollarPrice")), "currency": "USD"} if raw.get("dollarPrice") is not None else None,
        "benefits": [b for b in (_text(v) for v in as_list(raw.get("benefits"))) if b] or None,
    }


def _embed_link(code):
    match = _IFRAME_SRC_RE.search(code or "")
    return match.group(1) if match else None


def _taken_after(value, published_at):
    """True when an EXIF date falls on a day after the publish day. The site
    writes the moment of the request as `Date Taken` when the file carries no
    date of its own, so a picture published on Oct 4 reads as taken today
    (deviation 1388340491, 2026-11-23). A date it cannot read is kept."""
    match = _EXIF_DAY_RE.search(value or "")
    if not match or not published_at:
        return False
    try:
        taken = datetime.strptime(" ".join(match.groups()).title(), "%b %d %Y").date()
        published = date.fromisoformat(published_at[:10])
    except ValueError:
        return False
    return taken > published


def _exif(raw, published_at=None):
    out = [{"name": _text(as_dict(e).get("tag")), "value": _text(as_dict(e).get("value"))} for e in as_list(raw)]
    out = [e for e in out if e["name"] and e["value"]]
    return [e for e in out if not (e["name"] == "Date Taken" and _taken_after(e["value"], published_at))] or None


def parse_deviation(raw, mature_links=False, download_links=False):
    """A dadeviation/init answer -> the deviation in full: the list row plus
    its description, text, tags, files, prices and the wider counts."""
    deviation = as_dict(as_dict(raw).get("deviation"))
    row = parse_deviation_row(deviation, mature_links)
    if not row:
        return None
    ext = as_dict(deviation.get("extended"))
    blocked = bool(deviation.get("isBlocked")) and not mature_links
    media = deviation.get("media")
    download = as_dict(ext.get("download"))
    paid = as_dict(ext.get("pcp"))
    price = _price(paid) or row["price"]
    if price is not None:
        price["sales_count"] = (row["price"] or {}).get("sales_count")
        price["files"] = [_file(a) for a in as_list(paid.get("assets")) if a] or None
        price["zip_size_bytes"] = to_int(paid.get("zipFilesize"))
    location = as_dict(ext.get("locationTag"))
    out = {
        "id": row["id"],
        "uuid": (_text(ext.get("deviationUuid")) or "").lower() or None,
        "title": row["title"],
        "link": row["link"],
        "short_link": row["short_link"],
        "type": row["type"],
        "file_type": row["file_type"],
        "published_at": row["published_at"],
        "description": rich_text(ext.get("descriptionText")),
        "text": rich_text(deviation.get("textContent")),
        "tags": _named_tags(ext.get("tags")),
        "subject_tags": [{"name": _text(as_dict(t).get("name")), "type": _text(as_dict(t).get("type"))}
                         for t in as_list(ext.get("subjectTags")) if as_dict(t).get("name")] or None,
        "location_tag": _text(location.get("name")),
        "image": row["image"],
        "more_images": _extra_images(ext.get("additionalMedia"), blocked),
        "videos": (None if blocked else parse_videos(media)) or None,
        "embed_link": _embed_link(ext.get("embedCode")) if ext.get("isEmbeddable") else None,
        "original_file": _file(ext.get("originalFile")),
        "download": {**(_file(download) or {}), "link": _text(download.get("url")) if download_links else None}
        if download else None,
        "exif": _exif(ext.get("exif"), row["published_at"]),
    }
    for key in ("is_mature", "mature_level", "is_ai_generated", "is_ai_use_disallowed", "is_video", "is_gif",
                "is_multi_image", "is_downloadable", "is_purchasable", "is_adoptable", "has_merch",
                "is_commentable", "is_daily_deviation"):
        out[key] = row[key]
    out.update({
        "has_watermark": bool(ext.get("hasWatermark")),
        "is_protected": bool(ext.get("isDaProtected")),
        "is_featured_journal": bool(ext.get("isFeaturedJournal")) if "isFeaturedJournal" in ext else None,
        "license": row["license"],
        "on_sale_as": row["on_sale_as"],
        "price": price,
        "tier": _tier(deviation.get("tier")),
        "premium_folder": row["premium_folder"],
        "daily_deviation": row["daily_deviation"],
        "badges": _badges(ext.get("awardedBadges") or deviation.get("awardedBadges")) or None,
        "stats": _stats(deviation.get("stats"), ext.get("stats")),
        "groups_link": _text(ext.get("groupListUrl")),
        "author": row["author"],
    })
    return out


# ---- comments ------------------------------------------------------------------------

def parse_comment(raw):
    raw = as_dict(raw)
    comment_id = _id(raw.get("commentId"))
    if not comment_id:
        return None
    user = parse_user(raw.get("user"))
    hidden = bool(raw.get("isHidden") or raw.get("isAdminHidden") or raw.get("isDeleted") or raw.get("hidden"))
    return {
        "id": comment_id,
        "parent_id": _id(raw.get("parentId")),
        "text": None if hidden else rich_text(raw.get("textContent")),
        "posted_at": iso_utc(raw.get("posted")),
        "edited_at": iso_utc(raw.get("edited")),
        "likes_count": _count(raw.get("likes")),
        "replies_count": _count(raw.get("replies")),
        # The site's mark on the artist's own comments. `isAuthor` is about the viewer: false for a signed-out one.
        "is_by_author": bool(raw.get("isAuthorHighlited")),
        "is_featured": bool(raw.get("isFeatured")),
        "is_hidden": hidden,
        "user": {**{k: user[k] for k in ("id", "username", "link", "avatar_link", "type", "is_group")},
                 "title": _text(raw.get("authorInfo"))} if user else None,       # "Hobbyist Digital Artist", under the name
    }


def parse_comments(raw):
    """A comments/thread answer -> (comments, total, next cursor or None).
    Replies sit in the same list, each with its `parent_id`."""
    raw = as_dict(raw)
    comments = [c for c in (parse_comment(row) for row in as_list(raw.get("thread"))) if c]
    cursor = raw.get("cursor") if raw.get("hasMore") else None
    return comments, _count(raw.get("total")), _text(cursor)


# ---- profile -------------------------------------------------------------------------

def _website(*candidates):
    """The first candidate that is a web address, with its scheme."""
    for value in candidates:
        value = _text(value)
        if not value or " " in value or "." not in value:
            continue
        return value if re.match(r"^https?://", value, re.I) else "https://" + value.lstrip("/")
    return None


def _platform(link):
    """facebook.com/x -> facebook; art.tumblr.com -> tumblr; youtu.be/x -> youtube; None for junk."""
    labels = [label for label in refs.link_host(link).split(".") if label]
    return refs.platform_of(link) or (labels[-2] if len(labels) >= 2 else None)


def _social_links(raw, twitter=None):
    out = []
    for item in as_list(raw):
        link = _text(as_dict(item).get("value"))
        if link and "." in link and " " not in link:
            link = link if re.match(r"^https?://", link, re.I) else "https://" + link
            out.append({"platform": _platform(link), "link": link})
    if twitter and not any(entry["platform"] in ("twitter", "x") for entry in out):
        out.append({"platform": "twitter", "link": f"https://twitter.com/{twitter}"})
    return out


def _birthday(about):
    year, month, day = (to_int(about.get(k)) or None for k in ("dobYear", "dobMonth", "dobDay"))
    if not (year or month or day):
        return None
    return {"year": year, "month": month, "day": day}


def _members(raw):
    out = []
    for item in as_list(as_dict(raw).get("results")):
        item = as_dict(item)
        user = parse_user(item.get("user") or item)
        if user:
            out.append({k: user[k] for k in ("id", "username", "link", "avatar_link", "type", "is_group")})
    return out


def parse_profile(raw, info=None):
    """A dauserprofile/init/about answer (plus, when it came, the short
    user/info answer) -> the member or group as the About page shows it."""
    raw = as_dict(raw)
    owner = as_dict(raw.get("owner"))
    user = parse_user(owner)
    if not user:
        return None
    extra = as_dict(raw.get("pageExtraData"))
    stats = as_dict(extra.get("stats"))
    modules = {}
    for module in as_list(g(raw, "gruser", "page", "modules")):
        data = as_dict(as_dict(module).get("moduleData"))
        for key, value in data.items():
            if key != "dataKey":
                modules[key] = value
    about = as_dict(modules.get("about"))
    group_about = as_dict(modules.get("groupAbout"))
    group = as_dict(owner.get("extendedGroup"))
    profile = as_dict(g(as_dict(info), "user", "profile"))
    level, specialty = profile.get("artistLevel"), profile.get("artistSpeciality")
    bio = rich_text(about.get("textContent")) or rich_text(group_about.get("description"))
    tagline = _text(about.get("tagline")) or _text(extra.get("gruserTagline")) or _text(group_about.get("tagline"))
    cover = as_dict(g(modules, "coverDeviation", "coverDeviation"))
    website = _website(profile.get("website"), about.get("website"))
    social_links = _social_links(about.get("socialLinks"), _text(about.get("twitterUsername")))
    platform = refs.platform_of(website)
    if platform:        # a page on someone else's platform is a social link: `website` is the member's own site
        if not any(refs.same_page(website, entry["link"]) for entry in social_links):
            social_links.insert(0, {"platform": platform, "link": website})
        website = None
    return {
        "id": user["id"],
        "username": user["username"],
        "link": _text(extra.get("gruserUrl")) or user["link"],
        "avatar_link": user["avatar_link"],
        "type": user["type"],
        "is_group": user["is_group"],
        "tagline": tagline,
        "bio": bio,
        "is_artist": bool(about.get("isArtist")) if about else None,
        "artist_level": None if level in (None, "None") else _text(level),
        "artist_specialty": None if specialty in (None, "None") else _text(specialty),
        "country": _text(about.get("country")),
        "country_code": (_text(about.get("countrycode")) or "").upper() or None,
        "gender": _text(about.get("gender")),
        "age": to_int(about.get("age")) or None,
        "birthday": _birthday(about),
        "joined_at": iso_utc(extra.get("joinDate") or group.get("foundationTs") or group_about.get("foundationTs")),
        "interests": [{"name": _text(as_dict(i).get("label")), "value": _text(as_dict(i).get("value"))}
                      for i in as_list(about.get("interests")) if as_dict(i).get("value")] or None,
        "website": website,
        "website_label": _text(about.get("websiteLabel")) if website else None,
        "emails": emails_in(" ".join(filter(None, (bio, tagline)))),
        "social_links": social_links,
        "stats": {
            "deviations": _count(stats.get("deviations")),
            "watchers": _count(stats.get("watchers")),
            "watching": _count(stats.get("watching")),
            "favourites": _count(stats.get("favourites")),
            "page_views": _count(stats.get("pageviews")),
            "profile_comments": _count(stats.get("commentsReceivedProfile")),
            "comments_made": _count(stats.get("commentsMade")),
            "friends": _count(stats.get("friends")),
            "groups_admin": _count(stats.get("groupAdminships")),
            "groups_member": _count(stats.get("groupMemberships")),
            "subscription_tiers": _count(stats.get("tiers")),
            "premium_galleries": _count(stats.get("premiumGalleries")),
            "adoptables": _count(stats.get("adoptables")),
            "paid_downloads": _count(stats.get("pcp")),
            "merch": _count(stats.get("merch")),
            "originals": _count(stats.get("originals")),
            "commissions": _count(stats.get("anc")),
        },
        "group": {
            "members_count": _count(group.get("membersCount")),
            "admins_count": _count(group.get("adminCount")),
            "total_count": _count(group.get("totalCount")),
            "admins": _members(modules.get("groupAdmins")) or None,
        } if user["is_group"] else None,
        "badges": _badges(about.get("badges")) or None,
        "cover_image": None if cover.get("isBlocked") else parse_image(cover.get("media")),
        "sections": [s for s in (_text(v) for v in as_list(extra.get("layout"))) if s] or None,
    }
