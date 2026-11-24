"""Offline tests for the /deviantart/* request schemas: accepted forms,
rejected forms and the error message."""
import os
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deviantart import schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

LINK = "https://www.deviantart.com/damonwildfire/art/Dragon-Space-Rift-%28sold%29-1235476545"


def ok(schema, **query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, field, **query):
    data, error = load_query(schema, query)
    assert data is None and field in error["errors"], error
    return " ".join(error["errors"][field])


def test_search():
    assert ok(schemas.DeviationsSearchSchema, query="  red   dragon ") == {"query": "red dragon", "page": 1}
    assert ok(schemas.DeviationsSearchSchema, query="dragon", page="417")["page"] == 417
    assert "417" in bad(schemas.DeviationsSearchSchema, "page", query="dragon", page="418")       # the site's last page
    bad(schemas.DeviationsSearchSchema, "page", query="dragon", page="0")
    bad(schemas.DeviationsSearchSchema, "query")
    bad(schemas.DeviationsSearchSchema, "query", query="   ")
    bad(schemas.DeviationsSearchSchema, "query", query="x" * 201)
    # the site sorts a keyword search only for a signed-in member: no silent no-op
    assert "Unknown field" in bad(schemas.DeviationsSearchSchema, "sort", query="dragon", sort="most_recent")


@pytest.mark.parametrize("schema", [schemas.DeviationsDetailsSchema, schemas.DeviationsSimilarSchema,
                                    schemas.DeviationsCommentsSchema])
def test_deviation_is_an_id_or_a_link(schema):
    assert ok(schema, deviation="1235476545")["deviation"] == {"id": "1235476545", "username": None, "kind": None}
    assert ok(schema, deviation=LINK)["deviation"] == {"id": "1235476545", "username": "damonwildfire", "kind": "art"}
    assert ok(schema, deviation="http://fav.me/dkfkjsx")["deviation"]["id"] == "1235476545"
    assert "deviation id" in bad(schema, "deviation", deviation="dragon")
    assert "deviantart.com link" in bad(schema, "deviation", deviation="https://www.artstation.com/artwork/1")
    bad(schema, "deviation")
    bad(schema, "deviation", deviation="")
    bad(schema, "url", deviation="1235476545", url=LINK)                  # one param per input


def test_comments():
    data = ok(schemas.DeviationsCommentsSchema, deviation="104472399")
    assert data["sort"] == "newest" and data["cursor"] is None
    assert ok(schemas.DeviationsCommentsSchema, deviation="104472399", sort="OLDEST", cursor="3141672702+") == {
        "deviation": {"id": "104472399", "username": None, "kind": None}, "sort": "oldest", "cursor": "3141672702+"}
    assert ok(schemas.DeviationsCommentsSchema, deviation="104472399", sort="", cursor="")["sort"] == "newest"
    # `?cursor=3141672702+` unencoded reaches the server as "3141672702 ": the cursor goes on as the site wrote it
    assert ok(schemas.DeviationsCommentsSchema, deviation="104472399", cursor="3141672702 ")["cursor"] == "3141672702+"
    assert ok(schemas.DeviationsCommentsSchema, deviation="104472399", cursor="3126213785-")["cursor"] == "3126213785-"
    assert "newest, oldest" in bad(schemas.DeviationsCommentsSchema, "sort", deviation="104472399", sort="top")
    assert "next_cursor" in bad(schemas.DeviationsCommentsSchema, "cursor", deviation="104472399", cursor="page2")
    bad(schemas.DeviationsCommentsSchema, "cursor", deviation="104472399", cursor="1" * 41)
    bad(schemas.DeviationsCommentsSchema, "page", deviation="104472399", page="2")


def test_similar_daily_popular():
    assert ok(schemas.DeviationsSimilarSchema, deviation="104472399", page="3")["page"] == 3
    assert ok(schemas.DeviationsDailySchema) == {"date": None, "page": 1}
    assert ok(schemas.DeviationsDailySchema, date="2026-11-01", page="2") == {"date": "2026-11-01", "page": 2}
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert "past" in bad(schemas.DeviationsDailySchema, "date", date=tomorrow)                    # the site has no picks yet
    assert "YYYY-MM-DD" in bad(schemas.DeviationsDailySchema, "date", date="01/11/2026")
    bad(schemas.DeviationsDailySchema, "date", date="2026-02-30")
    assert ok(schemas.DeviationsPopularSchema) == {"page": 1}
    bad(schemas.DeviationsPopularSchema, "page", page="11")
    bad(schemas.DeviationsPopularSchema, "query", query="dragon")


def test_tags():
    assert ok(schemas.TagsDeviationsSchema, tag="Dragon") == {"tag": "dragon", "sort": "recommended", "page": 1}
    assert ok(schemas.TagsDeviationsSchema, tag="https://www.deviantart.com/tag/digitalart", sort="most_recent", page="5") == {
        "tag": "digitalart", "sort": "most_recent", "page": 5}
    assert ok(schemas.TagsDeviationsSchema, tag="#digital_art")["tag"] == "digital_art"
    assert "without spaces" in bad(schemas.TagsDeviationsSchema, "tag", tag="digital art")
    assert "recommended, most_recent" in bad(schemas.TagsDeviationsSchema, "sort", tag="dragon", sort="popular")
    bad(schemas.TagsDeviationsSchema, "tag")
    bad(schemas.TagsDeviationsSchema, "page", tag="dragon", page="1251")


def test_users_details_and_folders():
    assert ok(schemas.UsersDetailsSchema, username="JJcanvas") == {"username": "jjcanvas"}
    assert ok(schemas.UsersDetailsSchema, username="https://www.deviantart.com/sandara/about") == {"username": "sandara"}
    assert "username" in bad(schemas.UsersDetailsSchema, "username", username="two words")
    assert "deviantart.com link" in bad(schemas.UsersDetailsSchema, "username", username="https://x.com/sandara")
    bad(schemas.UsersDetailsSchema, "username")
    assert ok(schemas.UsersFoldersSchema, username="sandara") == {"username": "sandara", "type": "gallery"}
    assert ok(schemas.UsersFoldersSchema, username="sandara", type="Favourites")["type"] == "favourites"
    assert "gallery, favourites" in bad(schemas.UsersFoldersSchema, "type", username="sandara", type="collection")


def test_users_deviations():
    assert ok(schemas.UsersDeviationsSchema, username="sandara") == {
        "username": "sandara", "folder": "all", "sort": "newest", "query": None, "page": 1}
    data = ok(schemas.UsersDeviationsSchema, username="sandara", sort="relevance", page="3",
              folder="https://www.deviantart.com/sandara/gallery/10727768/tutorials")
    assert data["folder"] == "10727768" and data["sort"] == "relevance" and data["page"] == 3
    assert ok(schemas.UsersDeviationsSchema, username="sandara", folder="scraps", sort="oldest")["folder"] == "scraps"
    assert ok(schemas.UsersDeviationsSchema, username="sandara", folder="", sort="", query="")["folder"] == "all"
    assert ok(schemas.UsersDeviationsSchema, username="sandara", query=" dragon ")["query"] == "dragon"
    assert "newest, oldest, relevance" in bad(schemas.UsersDeviationsSchema, "sort", username="sandara", sort="popular")
    assert "folder id" in bad(schemas.UsersDeviationsSchema, "folder", username="sandara", folder="tutorials")
    # the site's gallery search takes no folder and no order: asking for one is refused, not ignored
    assert "whole gallery" in bad(schemas.UsersDeviationsSchema, "folder", username="sandara", query="dragon", folder="10727768")
    assert "no sort" in bad(schemas.UsersDeviationsSchema, "sort", username="sandara", query="dragon", sort="oldest")
    bad(schemas.UsersDeviationsSchema, "query", username="sandara", query="x" * 201)
    bad(schemas.UsersDeviationsSchema, "limit", username="sandara", limit="100")


def test_users_favourites():
    assert ok(schemas.UsersFavouritesSchema, username="sandara") == {"username": "sandara", "folder": "all", "page": 1}
    assert ok(schemas.UsersFavouritesSchema, username="sandara", folder="1500958", page="2")["folder"] == "1500958"
    assert "no scraps" in bad(schemas.UsersFavouritesSchema, "folder", username="sandara", folder="scraps")
    bad(schemas.UsersFavouritesSchema, "sort", username="sandara", sort="oldest")


def test_every_field_is_described():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and schema is not schemas.BaseSchema:
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name}"


def test_an_optional_param_sent_empty_is_the_absent_param():
    # a form or an automation that sends every field: `page=` and `date=` take their defaults
    assert ok(schemas.DeviationsDailySchema, date="", page="") == ok(schemas.DeviationsDailySchema)
    assert ok(schemas.DeviationsSearchSchema, query="dragon", page="")["page"] == 1
    data, error = load_query(schemas.DeviationsSearchSchema, {"query": ""})
    assert data is None and "query" in error["errors"]          # a required one sent empty is still refused
