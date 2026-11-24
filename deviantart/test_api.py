"""Offline tests for the /deviantart/* endpoint functions: the fixtures
through api.py with the transport and the cache stubbed out."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from deviantart import api  # noqa: E402
from deviantart.fetch import DeviantartNotFound, DeviantartUpstreamError  # noqa: E402
from deviantart.test_parsers import load  # noqa: E402

LINK = "https://www.deviantart.com/damonwildfire/art/Dragon-Space-Rift-%28sold%29-1235476545"
BARE = {"id": "1235476545", "username": None, "kind": None}


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(api, "cached_call", lambda namespace, data, fn, ttl: fn(**data))
    monkeypatch.setattr(config, "DEVIANTART_MATURE_IMAGE_LINKS", False)
    monkeypatch.setattr(config, "DEVIANTART_DOWNLOAD_LINKS", False)


def _answers(monkeypatch, name, fixture, calls=None):
    def fake(*args, **kwargs):
        if calls is not None:
            calls.append(args)
        if isinstance(fixture, Exception):
            raise fixture
        return load(fixture) if isinstance(fixture, str) and not fixture.startswith("http") else fixture
    monkeypatch.setattr(api, name, fake)


def test_search_pages(monkeypatch):
    _answers(monkeypatch, "fetch_search", "search_dragon")
    out = api.deviations_search(query="dragon", page=1)
    assert list(out) == ["query", "results", "pagination"] and len(out["results"]) == 24
    assert out["pagination"]["items_per_page"] == 24 and out["pagination"]["total_count"] > 90000
    assert out["pagination"]["total_pages"] == 417                       # the site's own last page, not total / 24
    _answers(monkeypatch, "fetch_search", "search_no_result")
    assert api.deviations_search(query="zqxjkvwpyy83", page=1)["pagination"] == {
        "page": 1, "items_per_page": 24, "total_pages": 0, "total_count": 0}
    _answers(monkeypatch, "fetch_search", "search_past_end")
    past = api.deviations_search(query="dragon", page=300)
    assert past["results"] == [] and past["pagination"]["has_next"] is False and past["pagination"]["total_count"] is None


def test_tag_daily_popular(monkeypatch):
    calls = []
    _answers(monkeypatch, "fetch_tag", "tag_dragon_most_recent", calls)
    out = api.tags_deviations(tag="dragon", sort="most_recent", page=2)
    assert calls == [("dragon", "most-recent", 2)]
    assert out["tag"] == "dragon" and out["link"] == "https://www.deviantart.com/tag/dragon" and out["sort"] == "most_recent"
    assert out["pagination"] == {"page": 2, "items_per_page": 24, "has_next": True, "total_pages": None, "total_count": None}
    _answers(monkeypatch, "fetch_tag", "tag_unknown", calls)
    empty = api.tags_deviations(tag="zqxjkvwpyy83", sort="recommended", page=1)
    assert calls[-1] == ("zqxjkvwpyy83", None, 1) and empty["results"] == [] and empty["pagination"]["has_next"] is False
    _answers(monkeypatch, "fetch_daily", "daily_2026_11_01")
    day = api.deviations_daily(date="2026-11-01", page=1)
    assert day["date"] == "2026-11-01" and len(day["results"]) == 12 and day["pagination"]["has_next"] is False
    _answers(monkeypatch, "fetch_popular", "popular_page_2")
    assert api.deviations_popular(page=2)["pagination"]["has_next"] is False


def test_details_from_a_link_needs_no_lookup(monkeypatch):
    calls, lookups = [], []
    _answers(monkeypatch, "fetch_deviation", "deviation_image_1235476545", calls)
    _answers(monkeypatch, "fetch_deviation_link", LINK, lookups)
    out = api.deviations_details(deviation={"id": "1235476545", "username": "damonwildfire", "kind": "art"})
    assert out["id"] == 1235476545 and calls == [("1235476545", "damonwildfire", "art")] and lookups == []


def test_details_from_a_bare_id_asks_the_site_for_the_member(monkeypatch):
    calls = []
    _answers(monkeypatch, "fetch_deviation", "deviation_image_1235476545", calls)
    _answers(monkeypatch, "fetch_deviation_link", LINK)
    assert api.deviations_details(deviation=BARE)["title"] == "Dragon Space Rift (sold)"
    assert calls == [("1235476545", "damonwildfire", "art")]
    _answers(monkeypatch, "fetch_deviation_link", DeviantartNotFound("deviation 99999999999 not found"))
    with pytest.raises(DeviantartNotFound):
        api.deviations_details(deviation={"id": "99999999999", "username": None, "kind": None})


def test_a_link_with_the_wrong_member_is_tried_with_the_sites_own(monkeypatch):
    calls = []

    def deviation(id, username, kind=None):
        calls.append(username)
        if username != "damonwildfire":
            raise DeviantartNotFound("deviation 1235476545 not found")
        return load("deviation_image_1235476545")
    monkeypatch.setattr(api, "fetch_deviation", deviation)
    _answers(monkeypatch, "fetch_deviation_link", LINK)
    out = api.deviations_details(deviation={"id": "1235476545", "username": "sandara", "kind": "art"})
    assert out["author"]["username"] == "DamonWildFire" and calls == ["sandara", "damonwildfire"]
    calls.clear()
    monkeypatch.setattr(api, "fetch_deviation", lambda *a: (_ for _ in ()).throw(DeviantartNotFound("gone")))
    with pytest.raises(DeviantartNotFound):                                # the right member, and still unknown: one try
        api.deviations_details(deviation={"id": "1235476545", "username": "damonwildfire", "kind": "art"})


def test_the_switches_reach_the_parser(monkeypatch):
    _answers(monkeypatch, "fetch_deviation", "deviation_downloadable_906025231")
    ref = {"id": "906025231", "username": "sandara", "kind": "art"}
    assert api.deviations_details(deviation=ref)["download"]["link"] is None
    monkeypatch.setattr(config, "DEVIANTART_DOWNLOAD_LINKS", True)
    assert api.deviations_details(deviation=ref)["download"]["link"].startswith("https://www.deviantart.com/download/")
    _answers(monkeypatch, "fetch_deviation", "deviation_mature_212329228")
    assert api.deviations_details(deviation=ref)["image"] is None
    monkeypatch.setattr(config, "DEVIANTART_MATURE_IMAGE_LINKS", True)
    assert api.deviations_details(deviation=ref)["image"] is not None


def test_similar(monkeypatch):
    calls = []
    _answers(monkeypatch, "fetch_similar", "similar_104472399", calls)
    _answers(monkeypatch, "fetch_deviation_link", "https://www.deviantart.com/sandara/art/dragon-104472399")
    out = api.deviations_similar(deviation={"id": "104472399", "username": None, "kind": None}, page=2)
    assert calls == [("104472399", "sandara", 2)] and out["deviation_id"] == 104472399 and len(out["results"]) == 24
    assert out["pagination"]["has_next"] is True and out["pagination"]["total_count"] is None


def test_comments(monkeypatch):
    calls = []
    _answers(monkeypatch, "fetch_comments", "comments_104472399", calls)
    out = api.deviations_comments(deviation={"id": "104472399", "username": None, "kind": None}, sort="newest", cursor=None)
    assert list(out) == ["deviation_id", "sort", "total_count", "items_per_page", "comments", "next_cursor"]
    assert out["total_count"] == 668 and len(out["comments"]) == 50 and out["next_cursor"] == "3141672702+"
    assert calls == [("104472399", "newest", None)]


def test_comments_of_an_unknown_deviation_are_not_found(monkeypatch):
    _answers(monkeypatch, "fetch_comments", "comments_none")
    _answers(monkeypatch, "fetch_deviation_link", DeviantartNotFound("deviation 99999999999 not found"))
    with pytest.raises(DeviantartNotFound):
        api.deviations_comments(deviation={"id": "99999999999", "username": None, "kind": None}, sort="newest", cursor=None)
    _answers(monkeypatch, "fetch_deviation_link", LINK)                    # a real deviation nobody commented on
    out = api.deviations_comments(deviation=BARE, sort="newest", cursor=None)
    assert out["comments"] == [] and out["total_count"] == 0 and out["next_cursor"] is None


def test_user_details(monkeypatch):
    _answers(monkeypatch, "fetch_profile", "profile_jjcanvas")
    _answers(monkeypatch, "fetch_user_info", "user_info_jjcanvas")
    out = api.users_details(username="jjcanvas")
    assert out["artist_level"] == "Professional" and out["emails"] == ["artist@example.com"]
    _answers(monkeypatch, "fetch_user_info", DeviantartUpstreamError("HTTP 500"))
    out = api.users_details(username="jjcanvas")                          # the profile stands without the short info
    assert out["username"] == "JJcanvas" and out["artist_level"] is None and out["website"] == "https://www.jorgejacinto.com"
    info_calls = []
    _answers(monkeypatch, "fetch_profile", "profile_group")
    _answers(monkeypatch, "fetch_user_info", "user_info_jjcanvas", info_calls)
    assert api.users_details(username="community")["is_group"] is True and info_calls == []
    _answers(monkeypatch, "fetch_profile", DeviantartNotFound("user zqxjkvwpyy83 not found"))
    with pytest.raises(DeviantartNotFound):
        api.users_details(username="zqxjkvwpyy83")


def test_gallery(monkeypatch):
    calls = []
    _answers(monkeypatch, "fetch_gallery", "gallery_sandara", calls)
    out = api.users_deviations(username="sandara", folder="all", sort="relevance", query=None, page=2)
    assert calls == [("sandara", "gallery", "all", "personalized", 2)]
    assert list(out) == ["username", "link", "query", "sort", "folder", "results", "pagination"]
    assert out["link"] == "https://www.deviantart.com/sandara/gallery" and out["sort"] == "relevance"
    assert out["folder"] == {"id": None, "name": "All", "kind": "all", "items_count": 833}
    assert out["pagination"] == {"page": 2, "items_per_page": 60, "total_pages": 14, "total_count": 796}
    _answers(monkeypatch, "fetch_gallery", "gallery_past_end")
    assert api.users_deviations(username="sandara", folder="all", sort="newest", query=None, page=100)["results"] == []
    _answers(monkeypatch, "fetch_gallery", "gallery_empty")
    empty = api.users_deviations(username="yostone2", folder="all", sort="newest", query=None, page=1)
    assert empty["results"] == [] and empty["pagination"]["total_count"] == 0
    _answers(monkeypatch, "fetch_gallery", "gallery_unknown_folder")
    with pytest.raises(DeviantartNotFound) as e:
        api.users_deviations(username="sandara", folder="999999999", sort="newest", query=None, page=1)
    assert "folder 999999999" in str(e.value)


def test_gallery_search_and_favourites(monkeypatch):
    calls = []
    _answers(monkeypatch, "fetch_gallery_search", "gallery_search_dragon", calls)
    out = api.users_deviations(username="sandara", folder="all", sort="newest", query="dragon", page=1)
    assert calls == [("sandara", "dragon", 1)] and out["query"] == "dragon" and out["sort"] is None and out["folder"] is None
    assert out["pagination"]["total_count"] == 160 and out["pagination"]["total_pages"] == 3
    _answers(monkeypatch, "fetch_gallery_search", "gallery_search_no_result")
    assert api.users_deviations(username="sandara", folder="all", sort="newest", query="zq", page=1)["results"] == []
    _answers(monkeypatch, "fetch_gallery", "favourites_sandara", calls)
    fav = api.users_favourites(username="sandara", folder="all", page=1)
    assert calls[-1] == ("sandara", "collection", "all", None, 1) and len(fav["results"]) == 59
    assert fav["link"] == "https://www.deviantart.com/sandara/favourites" and fav["pagination"]["total_count"] == 75


def test_folders_are_read_to_the_end(monkeypatch):
    first = dict(load("folders_favourites"), hasMore=True, nextOffset=25)
    pages, calls = [first, load("folders_gallery")], []

    def folders(username, kind, offset):
        calls.append((username, kind, offset))
        return pages[len(calls) - 1]
    monkeypatch.setattr(api, "fetch_folders", folders)
    out = api.users_folders(username="sandara", type="favourites")
    assert calls == [("sandara", "collection", 0), ("sandara", "collection", 25)]
    assert out["count"] == 20 and out["type"] == "favourites" and out["folders"][0]["name"] == "Featured"
