"""The /deviantart/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Caching (cache.cached_call) sits here, keyed on what the upstream call
depends on:

  deviantart.deviation_ref   a deviation id -> its member's name and kind
                             (the site's /deviation/<id> redirect). The
                             deviation and "more like this" calls need the
                             name, so a bare id costs this one request, once
  deviantart.deviation       a deviation in full, by id
  the lists                  one row per page of each list

users/details is not cached here: its route caches it, so that the website
contacts option shares the row (routes.py).

A list publishes a total only where the site does (the keyword search's
estimate, a gallery's count); the others carry `has_next`. A page past the
end is an empty page.
"""
import math

import config
from cache import cached_call
from deviantart import cache_config as ttl
from deviantart import parsers
from deviantart import refs
from deviantart.fetch import (BROWSE_PAGE_SIZE, COMMENTS_PAGE_SIZE, GALLERY_PAGE_SIZE,
                              SEARCH_LAST_PAGE, DeviantartNotFound, DeviantartUpstreamError, fetch_comments,
                              fetch_daily, fetch_deviation, fetch_deviation_link, fetch_folders, fetch_gallery,
                              fetch_gallery_search, fetch_popular, fetch_profile, fetch_search, fetch_similar,
                              fetch_tag, fetch_user_info)

MAX_FOLDER_PAGES = 20       # 500 folders: the folder list is read to its end, 25 a call


def _mature_links():
    return bool(config.DEVIANTART_MATURE_IMAGE_LINKS)


def _pagination(page, per_page, has_next, total=None, last_page=None):
    """The block route_glue.paginate lifts. With a total: its pages (capped at
    the site's own last page). Without: `has_next` and null totals."""
    if total is None:
        return {"page": page, "items_per_page": per_page, "has_next": bool(has_next),
                "total_pages": None, "total_count": None}
    pages = math.ceil(total / per_page) if total else 0
    if last_page:
        pages = min(pages, last_page)
    return {"page": page, "items_per_page": per_page, "total_pages": pages, "total_count": total}


# ---- a deviation's member and kind ---------------------------------------------------

def _lookup_ref(id):
    username, kind = refs.link_parts(fetch_deviation_link(id))
    if not username:
        raise DeviantartNotFound(f"deviation {id} not found")
    return {"username": username, "kind": kind}


def _ref(deviation, fresh=False):
    """(username, kind) of a deviation: from the caller's link when it shows
    them, else from the site's redirect (cached)."""
    if deviation.get("username") and not fresh:
        return deviation["username"], deviation.get("kind")
    found = cached_call("deviantart.deviation_ref", {"id": deviation["id"]}, _lookup_ref, ttl.DEVIATION_REF_CACHE)
    return found["username"], found["kind"]


def _with_ref(deviation, call):
    """call(username, kind). A link whose member name the site does not know
    for this id (a renamed member, a mistyped link) is tried once more with
    the name the site itself gives."""
    username, kind = _ref(deviation)
    try:
        return call(username, kind)
    except DeviantartNotFound:
        if not deviation.get("username"):
            raise
        actual, kind = _ref(deviation, fresh=True)
        if actual == username:
            raise
        return call(actual, kind)


# ---- deviations/search ---------------------------------------------------------------

def _search(query, page):
    rows, has_next, total = parsers.parse_browse(fetch_search(query, page), _mature_links())
    if not rows and page > 1:
        pagination = _pagination(page, BROWSE_PAGE_SIZE, False)     # past the end the site names no total
    else:
        pagination = _pagination(page, BROWSE_PAGE_SIZE, has_next, total or 0, SEARCH_LAST_PAGE)
    return {"query": query, "results": rows, "pagination": pagination}


def deviations_search(**data):
    return cached_call("deviantart.search", data, _search, ttl.SEARCH_CACHE)


# ---- tags/deviations -----------------------------------------------------------------

def _tag(tag, sort, page):
    rows, has_next, _ = parsers.parse_browse(fetch_tag(tag, refs.TAG_SORTS[sort], page), _mature_links())
    return {"tag": tag, "link": refs.tag_link(tag), "sort": sort, "results": rows,
            "pagination": _pagination(page, BROWSE_PAGE_SIZE, has_next)}


def tags_deviations(**data):
    return cached_call("deviantart.tag", data, _tag, ttl.TAG_CACHE)


# ---- deviations/daily, deviations/popular --------------------------------------------

def _daily(date, page):
    rows, has_next, _ = parsers.parse_browse(fetch_daily(date, page), _mature_links())
    return {"date": date, "results": rows, "pagination": _pagination(page, BROWSE_PAGE_SIZE, has_next)}


def deviations_daily(**data):
    return cached_call("deviantart.daily", data, _daily, ttl.DAILY_CACHE)


def _popular(page):
    rows, has_next, _ = parsers.parse_browse(fetch_popular(page), _mature_links())
    return {"results": rows, "pagination": _pagination(page, BROWSE_PAGE_SIZE, has_next)}


def deviations_popular(**data):
    return cached_call("deviantart.popular", data, _popular, ttl.POPULAR_CACHE)


# ---- deviations/details --------------------------------------------------------------

def deviations_details(deviation):
    """A deviation in full: description, text, tags, image, video files, the
    original file, prices, counts and its author."""
    def load(id):
        raw = _with_ref(deviation, lambda username, kind: fetch_deviation(id, username, kind))
        record = parsers.parse_deviation(raw, _mature_links(), bool(config.DEVIANTART_DOWNLOAD_LINKS))
        if not record:
            raise DeviantartNotFound(f"deviation {id} not found")
        return record
    # .v2 (2026-11-23): rows written before it carry two stats the site never really fills
    # .v3 (2026-11-24): rows written before it can carry the moment of the request as the EXIF `Date Taken`
    return cached_call("deviantart.deviation.v3", {"id": deviation["id"]}, load, ttl.DEVIATION_CACHE)


# ---- deviations/similar --------------------------------------------------------------

def deviations_similar(deviation, page):
    """The site's "more like this" for a deviation."""
    def load(id, page):
        raw = _with_ref(deviation, lambda username, kind: fetch_similar(id, username, page))
        rows, has_next, _ = parsers.parse_browse(raw, _mature_links())
        return {"deviation_id": int(id), "results": rows, "pagination": _pagination(page, BROWSE_PAGE_SIZE, has_next)}
    return cached_call("deviantart.similar", {"id": deviation["id"], "page": page}, load, ttl.SIMILAR_CACHE)


# ---- deviations/comments -------------------------------------------------------------

def deviations_comments(deviation, sort, cursor):
    """One page (50) of a deviation's comments, replies included (each names
    its `parent_id`). `next_cursor` is the `cursor` of the next page."""
    def load(id, sort, cursor):
        comments, total, next_cursor = parsers.parse_comments(fetch_comments(id, refs.COMMENT_SORTS[sort], cursor))
        if not comments and not total and not cursor:
            _ref({"id": id})        # the site answers an unknown id with an empty thread: ask it whether the id exists
        return {"deviation_id": int(id), "sort": sort, "total_count": total, "items_per_page": COMMENTS_PAGE_SIZE,
                "comments": comments, "next_cursor": next_cursor}
    # .v2 (2026-11-24): pages written before it mark none of the artist's own comments `is_by_author`
    return cached_call("deviantart.comments.v2", {"id": deviation["id"], "sort": sort, "cursor": cursor}, load,
                       ttl.COMMENTS_CACHE)


# ---- users/details -------------------------------------------------------------------

def users_details(username):
    """A member or group as the About page shows it. Cached by its route."""
    raw = fetch_profile(username)
    info = None
    if not (raw.get("owner") or {}).get("isGroup"):
        try:
            info = fetch_user_info(username)        # the names of the artist level and specialty
        except (DeviantartUpstreamError, DeviantartNotFound):
            info = None                             # the profile stands without them
    record = parsers.parse_profile(raw, info)
    if not record:
        raise DeviantartNotFound(f"user {username} not found")
    return record


# The route caches this answer under the function's name. The new name (2026-11-23) keeps the rows written in the old
# shape, with `real_name` and a platform page in `website`, from being served.
users_details.__name__ = "users_details_v2"


# ---- users/deviations, users/favourites ----------------------------------------------

def _folder_page(username, kind, folder, order, page, query=None):
    if query:
        raw = fetch_gallery_search(username, query, page)
    else:
        raw = fetch_gallery(username, kind, folder, order, page)
    rows, has_next, total, found = parsers.parse_gallery(raw, _mature_links())
    if not query and found is None:
        # every real folder, an empty one too, comes with its own record
        raise DeviantartNotFound(f"folder {folder} of user {username} not found")
    return rows, has_next, total, found


def _gallery(username, folder, sort, query, page):
    rows, has_next, total, found = _folder_page(username, "gallery", folder, refs.GALLERY_SORTS[sort], page, query)
    return {
        "username": username,
        "link": refs.user_link(username) + "/gallery",
        "query": query,
        "sort": None if query else sort,
        "folder": {k: found[k] for k in ("id", "name", "kind", "items_count")} if found else None,
        "results": rows,
        "pagination": _pagination(page, GALLERY_PAGE_SIZE, has_next, total or 0),
    }


def users_deviations(**data):
    return cached_call("deviantart.gallery", data, _gallery, ttl.GALLERY_CACHE)


def _favourites(username, folder, page):
    rows, has_next, total, found = _folder_page(username, "collection", folder, None, page)
    return {
        "username": username,
        "link": refs.user_link(username) + "/favourites",
        "folder": {k: found[k] for k in ("id", "name", "kind", "items_count")} if found else None,
        "results": rows,
        "pagination": _pagination(page, GALLERY_PAGE_SIZE, has_next, total or 0),
    }


def users_favourites(**data):
    return cached_call("deviantart.favourites", data, _favourites, ttl.GALLERY_CACHE)


# ---- users/folders -------------------------------------------------------------------

def _folders(username, type):
    folders, offset = [], 0
    for _ in range(MAX_FOLDER_PAGES):
        found, offset = parsers.parse_folders(fetch_folders(username, refs.FOLDER_TYPES[type], offset))
        folders.extend(found)
        if offset is None or not found:
            break
    return {"username": username, "type": type, "count": len(folders), "folders": folders}


def users_folders(**data):
    return cached_call("deviantart.folders", data, _folders, ttl.FOLDERS_CACHE)
