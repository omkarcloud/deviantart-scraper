"""Offline tests for the DeviantArt parsers and reference resolvers:
every parser against every fixture (happy path, sparse record, empty and
past-the-end answers, every kind of deviation)."""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deviantart import parsers, refs  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def load(name):
    """A fixture by name; a large one is kept packed (name.json.gz)."""
    path = os.path.join(FX, name + ".json")
    if os.path.exists(path + ".gz"):
        with gzip.open(path + ".gz", "rt", encoding="utf-8") as f:
            return json.load(f)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _walk(value):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _clean(value):
    """The response rules every answer keeps: snake_case keys, no `url`, no '' and no markup."""
    for node in _walk(value):
        if isinstance(node, dict):
            for key in node:
                assert key == key.lower() and " " not in key and key != "url", key
        elif isinstance(node, str):
            assert node.strip() == node and node != "", repr(node)
            assert "<p" not in node and "<br" not in node and "&amp;" not in node, node[:80]


ROW_KEYS = ["id", "title", "link", "short_link", "type", "file_type", "published_at", "excerpt", "image",
            "is_mature", "mature_level", "is_ai_generated", "is_ai_use_disallowed", "is_video", "is_gif",
            "is_multi_image", "is_downloadable", "is_purchasable", "is_adoptable", "has_merch", "is_commentable",
            "is_daily_deviation", "license", "on_sale_as", "price", "premium_folder", "daily_deviation", "stats",
            "author"]


# ---- lists ---------------------------------------------------------------------------

def test_search_page():
    rows, has_next, total = parsers.parse_browse(load("search_dragon"))
    assert len(rows) == 24 and has_next is True and total > 90000
    first = rows[0]
    assert list(first) == ROW_KEYS
    assert first["id"] == 1235476545 and first["title"] == "Dragon Space Rift (sold)"
    assert first["link"].startswith("https://www.deviantart.com/damonwildfire/art/")
    assert first["short_link"] == "http://fav.me/dkfkjsx"
    assert first["published_at"] == "2025-08-29T12:14:48Z"            # 05:14:48-0700 in the raw answer
    assert first["type"] == "image" and first["file_type"] == "png"
    image = first["image"]
    assert image["width"] == 1920 and image["height"] == 908
    assert "/v1/fill/w_1920,h_908,q_80,strp/dragon_space_rift_sold__by_damonwildfire_dkfkjsx-fullview.jpg?token=" in image["link"]
    assert "-pre.jpg?token=" in image["preview_link"] and "-300w.jpg?token=" in image["thumbnail_link"]
    assert first["stats"] == {"views": first["stats"]["views"], "favourites": 387, "comments": 9, "downloads": 0,
                              "private_collections": 1}
    author = first["author"]
    assert author["username"] == "DamonWildFire" and author["link"] == "https://www.deviantart.com/damonwildfire"
    assert author["id"] == 46905550 and author["is_group"] is False
    # what the profile page shows stays on users/details: a list row names no gender, age or join date
    assert not {"gender", "sex", "age", "joined_at", "website"} & set(author)
    _clean(rows)


def test_search_rows_with_a_price():
    rows, _, _ = parsers.parse_browse(load("search_dragon"))
    priced = [row for row in rows if row["price"]]
    assert priced, "the fixture holds paid downloads"
    price = priced[0]["price"]
    assert price["currency"] == "USD" and isinstance(price["amount"], float) and isinstance(price["points"], int)
    assert priced[0]["is_purchasable"] is True and priced[0]["on_sale_as"] == ["pcp"]


@pytest.mark.parametrize("name,total", [("search_no_result", 0), ("search_past_end", 0), ("tag_unknown", None),
                                        ("tag_past_end", None)])
def test_empty_answers_are_empty_pages(name, total):
    assert parsers.parse_browse(load(name)) == ([], False, total)


def test_tag_pages():
    rows, has_next, total = parsers.parse_browse(load("tag_dragon"))
    assert len(rows) == 24 and has_next is True and total is None       # a tag publishes no total
    recent, _, _ = parsers.parse_browse(load("tag_dragon_most_recent"))
    stamps = [row["published_at"] for row in recent]
    assert stamps == sorted(stamps, reverse=True) and stamps[0].startswith("2026-11-23")
    assert not {row["id"] for row in rows} & {row["id"] for row in recent}
    _clean(recent)


def test_mature_rows_keep_their_row_without_image_links():
    rows, _, _ = parsers.parse_browse(load("tag_dragon_most_recent"))
    mature = [row for row in rows if row["is_mature"]]
    assert mature and all(row["image"] is None for row in mature)
    assert all(row["title"] and row["link"] and row["author"] for row in mature)
    assert {row["mature_level"] for row in mature} <= {"moderate", "strict"}
    shown, _, _ = parsers.parse_browse(load("tag_dragon_most_recent"), mature_links=True)
    assert all(row["image"] and "token=" in row["image"]["link"] for row in shown if row["is_mature"])


def test_daily_deviations():
    rows, has_next, _ = parsers.parse_browse(load("daily"))
    assert len(rows) == 24 and has_next is True
    assert all(row["is_daily_deviation"] for row in rows)
    day, more, _ = parsers.parse_browse(load("daily_2026_11_01"))
    assert len(day) == 12 and more is False                              # one day's picks, a short last page
    _clean(rows)


def test_similar_and_popular():
    rows, has_next, _ = parsers.parse_browse(load("similar_104472399"))
    assert len(rows) == 24 and has_next is True
    first, more, _ = parsers.parse_browse(load("popular"))
    assert len(first) == 24 and more is True
    last, more, _ = parsers.parse_browse(load("popular_page_2"))
    assert 0 < len(last) < 24 and more is False                          # the home feed is short
    kinds = {row["type"] for row in first + last + rows}
    assert kinds <= {"image", "literature", "journal", "film", "status", "tier", "pdf"}
    _clean(first)


# ---- gallery / favourites / folders --------------------------------------------------

def test_gallery_page():
    rows, has_next, total, folder = parsers.parse_gallery(load("gallery_sandara"))
    assert len(rows) == 60 and has_next is True and total == 796
    assert folder["name"] == "All" and folder["id"] is None and folder["kind"] == "all" and folder["type"] == "gallery"
    assert rows[0]["title"] == "Toothhopper" and rows[0]["author"]["username"] == "sandara"
    assert rows[0]["author"]["tagline"] is None                          # a gallery row carries the member's identity only
    stamps = [row["published_at"] for row in rows]
    assert stamps == sorted(stamps, reverse=True)
    _clean(rows)


def test_gallery_folder_and_edges():
    rows, has_next, total, folder = parsers.parse_gallery(load("gallery_sandara_folder"))
    assert len(rows) == 7 and has_next is False and total == 7
    assert folder["id"] == 10727768 and folder["name"] == "Tutorials" and folder["items_count"] == 7
    assert parsers.parse_gallery(load("gallery_empty"))[:3] == ([], False, 0)
    assert parsers.parse_gallery(load("gallery_empty"))[3]["name"] == "All"      # a member without art still has the folder
    rows, has_next, total, folder = parsers.parse_gallery(load("gallery_past_end"))
    assert rows == [] and has_next is False and total == 796 and folder is not None
    assert parsers.parse_gallery(load("gallery_unknown_folder")) == ([], False, 0, None)   # no folder record: unknown


def test_gallery_search_and_favourites():
    rows, has_next, total, folder = parsers.parse_gallery(load("gallery_search_dragon"))
    assert len(rows) == 60 and has_next is True and total == 160 and folder is None
    assert all(row["author"]["username"] == "sandara" for row in rows)
    assert parsers.parse_gallery(load("gallery_search_no_result")) == ([], False, 0, None)
    rows, has_next, total, folder = parsers.parse_gallery(load("favourites_sandara"))
    assert len(rows) == 59 and has_next is True and total == 75
    assert folder["type"] == "favourites"
    assert len({row["author"]["username"] for row in rows}) > 10         # other members' art
    _clean(rows)


def test_folders():
    folders, next_offset = parsers.parse_folders(load("folders_gallery"))
    assert len(folders) == 17 and next_offset is None
    names = [f["name"] for f in folders]
    assert names[:3] == ["Featured", "Tutorials", "stuff"]
    featured = folders[0]
    assert featured["id"] == 514931 and featured["kind"] == "featured" and featured["items_count"] == 459
    assert featured["type"] == "gallery" and featured["thumbnail_link"].startswith("https://images-wixmp-")
    favourites, _ = parsers.parse_folders(load("folders_favourites"))
    assert [f["name"] for f in favourites] == ["Featured", "Dragon bust", "Gifts"]
    assert {f["type"] for f in favourites} == {"favourites"}
    _clean(folders)


# ---- one deviation, every kind -------------------------------------------------------

def test_deviation_image():
    d = parsers.parse_deviation(load("deviation_image_1235476545"))
    assert d["id"] == 1235476545 and d["uuid"] == "1289eee6-84c2-6f04-dc7c-c00ac1fd4b67"
    assert d["type"] == "image" and d["file_type"] == "png" and d["text"] is None
    assert d["description"].startswith("Owner: https://www.furaffinity.net/user/moonhybrid/")
    assert "\n- Payment via Lava.top (Visa, Paypal, Stripe and other)" in d["description"]     # a list item, on its own line
    assert len(d["description"]) > 1000                                    # the whole text, not the 1,000-character excerpt
    assert d["tags"][:3] == ["dragon", "adoptable", "adoptablesopen"] and len(d["tags"]) == 17
    assert d["original_file"] == {"type": "png", "width": 4577, "height": 2164, "size_bytes": 3880357}
    assert d["has_watermark"] is True and d["is_protected"] is True and d["is_ai_use_disallowed"] is True
    assert d["stats"]["favourites"] == 387 and d["stats"]["groups"] == 39
    assert d["badges"][0]["name"] == "Quartz" and d["badges"][0]["image_link"].endswith("glass.png?5")
    assert d["groups_link"] == "https://www.deviantart.com/deviation/1235476545/groups"
    assert d["download"] is None and d["videos"] is None and d["more_images"] is None and d["price"] is None
    assert d["author"]["username"] == "DamonWildFire"
    _clean(d)


def test_deviation_stats_are_only_real_counts():
    # the site answers today=1 and shares=0 on every deviation, one with 2.1M views: neither is a count
    names = [f.split(".")[0] for f in sorted(os.listdir(FX)) if f.startswith("deviation_")]
    assert len(names) == 12
    for name in names:
        raw = load(name)
        assert raw["deviation"]["extended"]["stats"]["today"] == 1 and raw["deviation"]["extended"]["stats"]["shares"] == 0
        assert set(parsers.parse_deviation(raw)["stats"]) == {"views", "favourites", "comments", "downloads",
                                                              "private_collections", "groups"}, name


def test_deviation_downloadable_keeps_the_link_off_unless_switched_on():
    raw = load("deviation_downloadable_906025231")
    d = parsers.parse_deviation(raw)
    assert d["is_downloadable"] is True
    assert d["download"] == {"type": "jpeg", "width": 1000, "height": 1509, "size_bytes": 1115936, "link": None}
    assert d["description"] == "Yup, playing this now."                    # an old post: HTML markup, no excerpt
    on = parsers.parse_deviation(raw, download_links=True)
    assert on["download"]["link"].startswith("https://www.deviantart.com/download/906025231/")


def test_deviation_film():
    d = parsers.parse_deviation(load("deviation_film_1265899841"))
    assert d["type"] == "film" and d["is_video"] is True and d["file_type"] == "video"
    assert [v["quality"] for v in d["videos"]] == ["360p", "480p", "720p"]
    assert d["videos"][0]["link"].endswith(".mp4") and d["videos"][0]["duration_seconds"] == 7
    assert d["embed_link"] == "https://backend.deviantart.com/embed/film/1265899841/1/"
    assert d["image"]["link"].startswith("https://images-wixmp-") and "token=" not in d["image"]["link"]   # a film's poster needs none
    assert d["daily_deviation"]["date"] == "2025-12-01" and d["daily_deviation"]["featured_by"]["username"] == "Malintra-Shadowmoon"
    assert d["daily_deviation"]["note"] == "Texts-Images-Videos by Grok-12 by Lavandalu"
    _clean(d)


def test_deviation_text_kinds_have_text_and_no_image():
    journal = parsers.parse_deviation(load("deviation_journal_1411998703"))
    assert journal["type"] == "journal" and journal["image"] is None and journal["original_file"] is None
    assert journal["is_featured_journal"] is True and journal["description"] is None
    assert "Steve's suggestions on how to leave a good comment" in journal["text"]
    assert "@M00nChi1d78" in journal["text"]                               # a mention, as the page writes it
    assert "\n- Tell the artist what caught your eye" in journal["text"]   # a numbered list's item
    literature = parsers.parse_deviation(load("deviation_literature_1402400830"))
    assert literature["type"] == "literature" and literature["image"] is None
    assert literature["text"] == "Ink-black birds scatter,\nWriting lines of free verse\nAcross a paper sky."
    assert literature["description"].startswith("An old poem that once received a Daily Deviation.")
    status = parsers.parse_deviation(load("deviation_status_1395743866"))
    assert status["type"] == "status" and status["image"] is None and status["tags"] == []
    assert status["text"].startswith("Which of these heads do you like most for a sculpted bust?")
    assert status["text"].endswith("4 - Wood Dragon") and "1 - Red Dragon\n" in status["text"]    # the poll's answers
    for record in (journal, literature, status):
        _clean(record)


def test_deviation_mature_is_kept_without_its_files():
    raw = load("deviation_mature_212329228")
    d = parsers.parse_deviation(raw)
    assert d["is_mature"] is True and d["mature_level"] == "strict"
    assert d["image"] is None and d["videos"] is None and d["more_images"] is None
    assert d["title"] == "Grey on Grey - 2" and d["original_file"]["width"] == 3368
    assert {"name": "Model", "value": "Canon EOS 5D Mark II"} in d["exif"]
    assert {"name": "Date Taken", "value": "Jun 7, 2011, 1:45:04 PM"} in d["exif"]     # two days before it was posted
    assert "Model:" in d["description"] and "<" not in d["description"]
    assert parsers.parse_deviation(raw, mature_links=True)["image"]["link"].startswith("https://images-wixmp-")


def test_exif_date_taken_after_the_publish_day_is_dropped():
    # Deviation 1388340491 (published 2026-10-04) answered "Date Taken: Nov 23, 2026 2:11:51 PM +00:00", the
    # moment of the request: the site's stand-in when the file has no date. Here on a real record (posted 2011-06-09Z).
    raw = load("deviation_mature_212329228")
    exif = raw["deviation"]["extended"]["exif"]
    taken = next(e for e in exif if e["tag"] == "Date Taken")
    taken["value"] = "Nov 23, 2026 2:11:51 PM +00:00"
    d = parsers.parse_deviation(raw)
    assert "Date Taken" not in {e["name"] for e in d["exif"]}
    assert {"name": "Model", "value": "Canon EOS 5D Mark II"} in d["exif"]        # the camera details stay
    taken["value"] = "Jun 9, 2011, 1:45:04 PM"                                     # the publish day itself is kept
    assert {"name": "Date Taken", "value": "Jun 9, 2011, 1:45:04 PM"} in parsers.parse_deviation(raw)["exif"]
    raw["deviation"]["extended"]["exif"] = [{"tag": "Date Taken", "value": "Nov 23, 2026 2:11:51 PM +00:00"}]
    assert parsers.parse_deviation(raw)["exif"] is None                           # nothing left: no EXIF


@pytest.mark.parametrize("value, published_at, after", [
    ("Nov 23, 2026 2:11:51 PM +00:00", "2026-10-04T14:51:49Z", True),
    ("Oct 5, 2026 9:00:00 AM +00:00", "2026-10-04T14:51:49Z", True),
    ("Oct 4, 2026 11:59:00 PM +00:00", "2026-10-04T14:51:49Z", False),
    ("Jun 7, 2011, 1:45:04 PM", "2011-06-09T02:49:24Z", False),
    ("June 12, 2011", "2011-06-09T02:49:24Z", True),
    ("unknown", "2011-06-09T02:49:24Z", False),                  # a date it cannot read is kept
    ("Nov 23, 2026 2:11:51 PM +00:00", None, False),             # no publish date to compare with
])
def test_exif_date_after_the_publish_day(value, published_at, after):
    assert parsers._taken_after(value, published_at) is after


def test_deviation_multi_image_and_ai():
    d = parsers.parse_deviation(load("deviation_multi_image_1378118840"))
    assert d["is_multi_image"] is True and d["is_gif"] is True and d["file_type"] == "gif"
    assert [m["position"] for m in d["more_images"]] == list(range(1, len(d["more_images"]) + 1))
    first = d["more_images"][0]
    assert first["file_name"] == "velours-cat.gif" and first["size_bytes"] == 3196958 and first["link"].startswith("https://")
    assert "💖" in d["description"]
    ai = parsers.parse_deviation(load("deviation_ai_1299080587"))
    assert ai["is_ai_generated"] is True and ai["exif"] is None            # nine empty EXIF rows are no EXIF
    _clean(d)


def test_deviation_prices():
    paid = parsers.parse_deviation(load("deviation_purchasable_954167393"))
    assert paid["price"] == {"amount": 5.0, "currency": "USD", "points": 400, "sales_count": 0,
                             "files": [{"type": "jpeg", "width": 3840, "height": 2160, "size_bytes": 9474989}],
                             "zip_size_bytes": 904}
    assert paid["subject_tags"][0] == {"name": "dragon", "type": "character"} and paid["location_tag"] == "Battlefield"
    tier = parsers.parse_deviation(load("deviation_tier_890944232"))
    assert tier["type"] == "tier"
    assert tier["tier"] == {"state": "active", "price": {"amount": 3.0, "currency": "USD"},
                            "benefits": ["4K WALLPAPERS", "VIP Artworks", "MY ABSOLUTE GRATITUDE ♥"]}
    locked = parsers.parse_deviation(load("deviation_premium_folder_1412015365"))
    assert locked["premium_folder"] == {"id": 103426746, "name": "Backroom Gallery", "access": "watchers",
                                        "link": "https://www.deviantart.com/y2kmaxx/gallery/103426746/backroom-gallery"}
    assert locked["description"] is None                                   # an empty editor document


def test_every_deviation_has_the_same_keys():
    names = [f.split(".")[0] for f in sorted(os.listdir(FX)) if f.startswith("deviation_")]
    assert len(names) == 12
    keys = [list(parsers.parse_deviation(load(name))) for name in names]
    assert all(k == keys[0] for k in keys)


def test_junk_is_none():
    assert parsers.parse_deviation({}) is None and parsers.parse_deviation(None) is None
    assert parsers.parse_deviation_row({"title": "no id"}) is None
    assert parsers.parse_browse(None) == ([], False, None)
    assert parsers.parse_gallery({}) == ([], False, None, None)
    assert parsers.parse_comments(None) == ([], None, None)
    assert parsers.parse_profile({}) is None and parsers.parse_folders(None) == ([], None)


# ---- comments ------------------------------------------------------------------------

def test_comments_page():
    comments, total, cursor = parsers.parse_comments(load("comments_104472399"))
    assert len(comments) == 50 and total == 668 and cursor == "3141672702+"
    first = comments[0]
    assert list(first) == ["id", "parent_id", "text", "posted_at", "edited_at", "likes_count", "replies_count",
                           "is_by_author", "is_featured", "is_hidden", "user"]
    assert first["id"] == 5276950136 and first["text"] == "cool" and first["posted_at"] == "2026-04-08T17:58:33Z"
    assert first["user"]["username"] == "Angellothefox" and first["user"]["link"] == "https://www.deviantart.com/angellothefox"
    more, _, next_cursor = parsers.parse_comments(load("comments_104472399_page_2"))
    assert len(more) == 50 and next_cursor and next_cursor != cursor
    assert not {c["id"] for c in comments} & {c["id"] for c in more}
    _clean(comments)


def test_comments_replies_and_none():
    comments, total, _ = parsers.parse_comments(load("comments_with_replies"))
    replies = [c for c in comments if c["parent_id"]]
    assert len(replies) == 8 and total == 668
    ids = {c["id"] for c in comments}
    assert all(c["parent_id"] in ids for c in replies)                     # a reply follows its parent on the same page
    assert any(c["replies_count"] for c in comments)
    assert "Hobbyist Digital Artist" in {c["user"]["title"] for c in comments}       # the line under a commenter's name
    assert comments[0]["posted_at"].startswith("2008-11-24")               # oldest first
    assert parsers.parse_comments(load("comments_none")) == ([], 0, None)


def test_comments_mark_the_artists_own():
    # Deviation 1265899841 by Lavandalu (2026-11-24): the site highlights her 16 replies (`isAuthorHighlited`);
    # `isAuthor` is false on every one, as it is about the viewer.
    comments, total, _ = parsers.parse_comments(load("comments_author_1265899841"))
    assert len(comments) == total == 37
    by_artist = [c for c in comments if c["user"] and c["user"]["username"] == "Lavandalu"]
    assert len(by_artist) == 16
    assert all(c["is_by_author"] for c in by_artist)
    assert not any(c["is_by_author"] for c in comments if c not in by_artist)


# ---- profile -------------------------------------------------------------------------

def test_profile_with_what_the_about_page_shows():
    p = parsers.parse_profile(load("profile_jjcanvas"), load("user_info_jjcanvas"))
    assert p["username"] == "JJcanvas" and p["link"] == "https://www.deviantart.com/jjcanvas" and p["is_group"] is False
    assert p["country"] == "Portugal" and p["country_code"] == "PT"
    assert p["gender"] == "male" and p["age"] == 37 and p["birthday"] == {"year": 1989, "month": 9, "day": 12}
    assert p["artist_level"] == "Professional" and p["artist_specialty"] == "Digital Art" and p["is_artist"] is True
    assert p["tagline"] == "Digital Illustrator - NO AI"
    assert p["emails"] == ["artist@example.com"]                   # written in the bio
    assert p["website"] == "http://www.jorgejacinto.com"
    assert p["joined_at"] == "2005-06-25T09:12:17Z"
    assert p["stats"]["deviations"] == 306 and p["stats"]["watchers"] > 50000 and p["stats"]["groups_member"] == 18
    assert p["badges"][0] == {"name": "King Llama", "description": "Llamas are awesome!", "count": p["badges"][0]["count"],
                              "image_link": "https://st.deviantart.net/badges/llama_king.gif"}
    assert p["group"] is None and p["cover_image"]["link"].startswith("https://images-wixmp-")
    keys = list(p)
    assert keys.index("website") < keys.index("emails") < keys.index("social_links") < keys.index("stats")
    _clean(p)


def test_profile_without_the_short_info_and_social_links():
    p = parsers.parse_profile(load("profile_sandara"))
    assert p["username"] == "sandara" and p["bio"] == "Commissions closed" and p["emails"] == []
    assert p["gender"] == "female" and p["age"] is None and p["birthday"] is None       # she shares neither
    assert p["website"] == "https://artofsandara.wixsite.com/art-of-sandara" and p["website_label"] == "All Art and Merch"
    assert p["social_links"] == [{"platform": "facebook", "link": "https://www.facebook.com/ArtofSandara3/"},
                                 {"platform": "instagram", "link": "https://www.instagram.com/art_of_sandara/"}]
    assert p["artist_level"] is None
    assert {"name": "Tools of the Trade", "value": "photoshop"} in p["interests"]
    assert p["stats"]["watchers"] > 200000 and p["stats"]["page_views"] > 7000000


def test_profile_has_no_real_name():
    # the site leaves it empty for a signed-out visitor, on every profile
    info = load("user_info_jjcanvas")
    assert info["user"]["profile"]["realName"] == ""
    assert "real_name" not in parsers.parse_profile(load("profile_jjcanvas"), info)
    for name in ("profile_sandara", "profile_sparse", "profile_group", "profile_platform_website"):
        assert "real_name" not in parsers.parse_profile(load(name)), name


def test_profile_platform_page_is_a_social_link_not_the_website():
    p = parsers.parse_profile(load("profile_platform_website"))     # kerembeyit: his "website" is his ArtStation page
    assert p["website"] is None and p["website_label"] is None      # so website contacts have nothing to read
    assert p["social_links"][0] == {"platform": "artstation", "link": "https://www.artstation.com/kerembeyit"}
    assert [entry["platform"] for entry in p["social_links"][1:]] == ["behance", "facebook", "instagram", "linkedin",
                                                                      "tumblr", "twitter"]
    assert p["emails"] == ["artist2@example.com"]                # the email in his bio stays
    _clean(p)


def _with_website(raw, website, label=None, social=None):
    raw = json.loads(json.dumps(raw))
    for module in raw["gruser"]["page"]["modules"]:
        about = module["moduleData"].get("about")
        if about is not None:
            about.update(website=website, websiteLabel=label)
            if social is not None:
                about["socialLinks"] = social
    return raw


def test_profile_platform_page_already_a_social_link_is_not_listed_twice():
    raw = _with_website(load("profile_sandara"), "facebook.com/ArtofSandara3", "My Facebook")
    p = parsers.parse_profile(raw)
    assert p["website"] is None and p["website_label"] is None
    assert p["social_links"] == [{"platform": "facebook", "link": "https://www.facebook.com/ArtofSandara3/"},
                                 {"platform": "instagram", "link": "https://www.instagram.com/art_of_sandara/"}]


def test_profile_platform_page_with_no_social_links():
    raw = _with_website(load("profile_sandara"), "https://www.patreon.com/sandara", "patreon", social=[])
    p = parsers.parse_profile(raw)
    assert p["website"] is None and p["social_links"] == [{"platform": "patreon", "link": "https://www.patreon.com/sandara"}]


@pytest.mark.parametrize("website", ["http://www.jorgejacinto.com", "https://therafa-arts.carrd.co",
                                     "http://labaladadelbardo.blogspot.com", "http://jkdesign.artstation.com/",
                                     "https://linktr.ee/loish"])
def test_profile_own_site_stays_the_website(website):
    raw = _with_website(load("profile_sandara"), website, "My site")
    p = parsers.parse_profile(raw)
    assert p["website"] == website and p["website_label"] == "My site"
    assert all(entry["link"] != website for entry in p["social_links"])


def test_profile_sparse_and_group():
    sparse = parsers.parse_profile(load("profile_sparse"))
    assert sparse["username"] == "yostone2" and sparse["avatar_link"] is None      # the site's default avatar is no avatar
    assert sparse["bio"] is None and sparse["website"] is None and sparse["badges"] is None and sparse["interests"] is None
    assert sparse["birthday"] == {"year": None, "month": 3, "day": 9} and sparse["country_code"] == "NO"
    assert sparse["stats"]["deviations"] == 0
    group = parsers.parse_profile(load("profile_group"))
    assert group["is_group"] is True and group["type"] == "group" and group["username"] == "Community"
    assert group["bio"].startswith("Welcome to the place where we BLEED AND BREED ART.")
    assert group["group"]["members_count"] > 60000 and group["group"]["admins_count"] == 26
    assert group["group"]["admins"][0]["username"] == "exarobibliologist"
    assert group["gender"] is None and group["country"] is None and group["joined_at"] == "2023-08-29T15:23:15Z"
    assert list(sparse) == list(group)
    _clean(group)


# ---- text ----------------------------------------------------------------------------

def test_rich_text_forms():
    assert parsers.rich_text({"excerpt": "", "html": {"type": "writer", "markup": "a<br /><br />b &amp; <b>c</b>"}}) == "a\n\nb & c"
    doc = {"version": 1, "document": {"type": "doc", "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": "Hi "}, {"type": "da-mention", "attrs": {"user": {"username": "sandara"}}},
                                          {"type": "hardBreak"}, {"type": "text", "text": "bye "},
                                          {"type": "da-emote", "attrs": {"data-emote": ":heart:"}}]},
        {"type": "horizontalRule"},
        {"type": "bulletList", "content": [{"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "one"}]}]}]}]}}
    assert parsers.rich_text({"html": {"type": "tiptap", "markup": json.dumps(doc)}}) == "Hi @sandara\nbye :heart:\n\n---\n\n- one"
    assert parsers.rich_text({"excerpt": " only the excerpt ", "html": {"type": "tiptap", "markup": "not json"}}) == "only the excerpt"
    # HTML that begins with a brace is still HTML (an old post has no excerpt to fall back on)
    assert parsers.rich_text({"excerpt": "", "html": {"type": "writer", "markup": "{ Commission } for a friend<br />thank you"}}) == "{ Commission } for a friend\nthank you"
    assert parsers.rich_text({"excerpt": "", "html": {"type": "writer", "markup": ""}}) is None
    assert parsers.rich_text(None) is None


def test_emails_in_text():
    assert parsers.emails_in("mail me: A.B@Example.com. or a.b@example.com, c_d+x@mail.co.uk!") == ["a.b@example.com", "c_d+x@mail.co.uk"]
    assert parsers.emails_in("no at-sign here, @sandara is a mention") == []
    assert parsers.emails_in(None) == []


# ---- refs ----------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("1235476545", {"id": "1235476545", "username": None, "kind": None}),
    (" 01235476545 ", {"id": "1235476545", "username": None, "kind": None}),
    ("https://www.deviantart.com/damonwildfire/art/Dragon-Space-Rift-%28sold%29-1235476545",
     {"id": "1235476545", "username": "damonwildfire", "kind": "art"}),
    ("www.deviantart.com/DamonWildFire/art/Dragon-Space-Rift-sold-1235476545?x=1#comments",
     {"id": "1235476545", "username": "damonwildfire", "kind": "art"}),
    ("https://www.deviantart.com/pearwood/journal/One-1411998703", {"id": "1411998703", "username": "pearwood", "kind": "journal"}),
    ("https://www.deviantart.com/sandara/status-update/Which-of-these-1395743866",
     {"id": "1395743866", "username": "sandara", "kind": "status-update"}),
    ("https://www.deviantart.com/ryky/tier/WALLPAPER-TIER-890944232", {"id": "890944232", "username": "ryky", "kind": "tier"}),
    ("https://www.deviantart.com/sandara/art/104472399", {"id": "104472399", "username": "sandara", "kind": "art"}),
    ("https://www.deviantart.com/deviation/1235476545", {"id": "1235476545", "username": None, "kind": None}),
    ("https://www.deviantart.com/view/1235476545", {"id": "1235476545", "username": None, "kind": None}),
    ("http://fav.me/dkfkjsx", {"id": "1235476545", "username": None, "kind": None}),
    ("fav.me/d1q77f3", {"id": "104472399", "username": None, "kind": None}),
    ("https://sandara.deviantart.com/art/dragon-104472399", {"id": "104472399", "username": "sandara", "kind": "art"}),
])
def test_resolve_deviation(value, expected):
    assert refs.resolve_deviation(value) == expected


@pytest.mark.parametrize("value", ["", "abc", "12 34", "https://www.deviantart.com/sandara", "https://www.deviantart.com/tag/dragon",
                                   "https://www.artstation.com/artwork/1235476545", "https://www.deviantart.com/sandara/gallery",
                                   "fav.me/xyz", "1234567890123"])
def test_resolve_deviation_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_deviation(value)


@pytest.mark.parametrize("value,expected", [
    ("sandara", "sandara"), ("JJcanvas", "jjcanvas"), ("@The-SixthLeafClover", "the-sixthleafclover"),
    ("https://www.deviantart.com/sandara", "sandara"), ("https://www.deviantart.com/Sandara/gallery/10727768/tutorials", "sandara"),
    ("deviantart.com/sandara/about", "sandara"), ("https://sandara.deviantart.com/", "sandara"),
    ("https://www.deviantart.com/sandara/art/dragon-104472399", "sandara"), ("team", "team"),
])
def test_resolve_user(value, expected):
    assert refs.resolve_user(value) == expected


@pytest.mark.parametrize("value", ["", "two words", "under_score", "https://www.deviantart.com/tag/dragon", "https://www.deviantart.com/",
                                   "https://example.com/sandara", "search", "-lead", "x" * 31, "http://fav.me/dkfkjsx"])
def test_resolve_user_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_user(value)


def test_resolve_tag_and_folder():
    assert refs.resolve_tag("Dragon") == "dragon" and refs.resolve_tag("#digital_art") == "digital_art"
    assert refs.resolve_tag("https://www.deviantart.com/tag/DigitalArt?order=most-recent") == "digitalart"
    for bad in ("", "digital art", "a-b", "https://www.deviantart.com/sandara", "x" * 61):
        with pytest.raises(ValueError):
            refs.resolve_tag(bad)
    assert refs.resolve_folder("10727768") == "10727768" and refs.resolve_folder("ALL") == "all"
    assert refs.resolve_folder("scraps") == "scraps"
    assert refs.resolve_folder("https://www.deviantart.com/sandara/gallery/10727768/tutorials") == "10727768"
    assert refs.resolve_folder("https://www.deviantart.com/sandara/favourites/1500958/featured") == "1500958"
    assert refs.resolve_folder("https://www.deviantart.com/sandara/gallery/scraps") == "scraps"
    for bad in ("", "tutorials", "-1", "https://www.deviantart.com/sandara/gallery", "https://www.deviantart.com/sandara/art/x-1"):
        with pytest.raises(ValueError):
            refs.resolve_folder(bad)


@pytest.mark.parametrize("link,platform", [
    ("http://www.artstation.com/kerembeyit", "artstation"), ("https://artstation.com/artist/artozi", "artstation"),
    ("www.behance.net/kerembeyit", "behance"), ("http://patreon.com/sakimichan", "patreon"),
    ("http://www.youtube.com/c/rossdraws", "youtube"), ("https://youtu.be/x1YYtJGG8oM", "youtube"),
    ("https://www.facebook.com/trongdaokts", "facebook"), ("https://pt-br.facebook.com/x", "facebook"),
    ("https://m.facebook.com/x", "facebook"), ("http://www.instagram.com/rykyartofficial", "instagram"),
    ("https://x.com/KBeyit", "x"), ("https://kerembeyit.tumblr.com/", "tumblr"),
    ("https://andreasrocha.gumroad.com/", "gumroad"), ("https://www.etsy.com/shop/AnneStokesGallery", "etsy"),
    ("http://hipolink.me/damonwildfire", "hipolink"), ("https://plus.google.com/+x", "google_plus"),
    # the member's own: a domain, a site builder, a portfolio on ArtStation's subdomain, a Linktree page
    ("http://www.jorgejacinto.com", None), ("http://darekzabrocki.com", None), ("https://therafa-arts.carrd.co", None),
    ("http://artofsandara.wixsite.com/art-of-sandara", None), ("http://labaladadelbardo.blogspot.com", None),
    ("http://jkdesign.artstation.com/", None), ("https://linktr.ee/wlop", None),
    # a name that only looks like a platform, and junk
    ("https://notfacebook.com/x", None), ("https://facebook.com.example.org/x", None), ("https://myx.com", None),
    ("http://", None), ("http://[bad", None), ("", None), (None, None),
])
def test_platform_of(link, platform):
    assert refs.platform_of(link) == platform


def test_same_page_ignores_the_scheme_www_case_and_slash():
    assert refs.same_page("facebook.com/ArtofSandara3", "https://www.facebook.com/artofsandara3/")
    assert not refs.same_page("https://www.facebook.com/one", "https://www.facebook.com/two")
    assert not refs.same_page("https://www.facebook.com/one", "http://[bad")
    assert refs.link_host("HTTP://WWW.ArtStation.com/x") == "artstation.com" and refs.link_host("http://[bad") == ""


def test_cursor_and_links():
    assert refs.offset_cursor(24) == "eyJvZmZzZXQiOjI0LCJ2ZXNwYV9jb250ZW50X2dyb3VwIjowfQ"      # as the site's own tag page writes it
    assert refs.short_id("dkfkjsx") == "1235476545" and refs.short_id("kfkjsx") is None
    assert refs.link_parts("https://www.deviantart.com/damonwildfire/art/Dragon-Space-Rift-%28sold%29-1235476545") == ("damonwildfire", "art")
    assert refs.link_parts("https://www.deviantart.com/") == (None, None) and refs.link_parts(None) == (None, None)
    assert refs.user_link("JJcanvas") == "https://www.deviantart.com/jjcanvas" and refs.user_link(None) is None
    assert refs.tag_link("dragon") == "https://www.deviantart.com/tag/dragon"
