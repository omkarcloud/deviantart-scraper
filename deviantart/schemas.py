"""Marshmallow request schemas for every /deviantart/* route.

ONE param per input (never a sibling `url` / `id` pair):

    deviation   a deviation id (1235476545) OR any deviantart.com deviation
                link (the full link, /deviation/<id>, a fav.me short link)
    username    a member's or group's name (sandara) OR a profile link
    tag         one tag (dragon, digitalart) OR a tag link
    folder      a folder id (10727768), `all`, `scraps` (gallery only) OR a
                gallery / favourites folder link

The site serves a signed-out visitor fixed page sizes: 24 deviations for
search, tags, daily, similar and popular; 60 for a gallery or favourites;
50 comments. Its keyword search has no sort for a signed-out visitor and
ends at page 417 (10,008 results).
"""
from marshmallow import ValidationError, pre_load, validates_schema

from deviantart import refs
from schema_fields import BaseSchema as _SharedBaseSchema
from schema_fields import ChoiceField, DateField, PageField, QueryField, RefField, StrippedString
from scraper_utils.schema import max_length as _max_length


class BaseSchema(_SharedBaseSchema):
    """The base of every /deviantart/* schema."""

    @pre_load
    def empty_is_absent(self, data, **kwargs):
        """An optional param sent empty (`page=`: a form or an automation
        that sends every field) is the absent param, so it takes its
        default (`page=` was refused as not a valid integer). A required
        param sent empty is still refused."""
        required = {field.data_key or name for name, field in self.fields.items() if field.required}
        return {key: value for key, value in data.items()
                if key in required or not (isinstance(value, str) and not value.strip())}


MAX_SEARCH_PAGE = 417       # the site's last search page (10,008 results); a page past the end of a shorter result is empty
MAX_TAG_PAGE = 1250         # a tag list ran to offset 20,016 and was empty at 30,000 (2026-11-21)
MAX_BROWSE_PAGE = 500       # daily / similar: offsets 4,992 and 2,400 answered (2026-11-21)
MAX_POPULAR_PAGE = 10       # the home feed of a signed-out visitor holds 28 rows
MAX_GALLERY_PAGE = 2000
MAX_CURSOR_LENGTH = 40


class DeviationRefField(RefField):
    resolver = staticmethod(refs.resolve_deviation)


class UserRefField(RefField):
    resolver = staticmethod(refs.resolve_user)


class TagRefField(RefField):
    resolver = staticmethod(refs.resolve_tag)


class FolderRefField(RefField):
    resolver = staticmethod(refs.resolve_folder)

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", refs.ALL_FOLDER)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        return refs.ALL_FOLDER if value is None else value        # `?folder=` means the default, as a missing one does


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?sort=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


class CursorField(StrippedString):
    """The `next_cursor` of the previous page (absent = the first page)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", None)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return None
        if len(value) > MAX_CURSOR_LENGTH or not _cursor_ok(value):
            raise ValidationError("Must be the next_cursor of a previous answer.")
        # A '+' written as it is in a query string arrives as a space and is trimmed away. The site hands
        # out no cursor without one (digits alone answered an empty page, 2026-11-21), so it goes back on.
        return value + "+" if value.isdigit() else value


def _cursor_ok(value):
    """A comments cursor is a comment id followed by '+' (4019889326+)."""
    return value[:-1].isdigit() and value.endswith(("+", "-")) or value.isdigit()


def _deviation_field():
    return DeviationRefField(metadata={"description": "deviation id (1235476545) or a deviantart.com deviation link"})


def _username_field():
    return UserRefField(metadata={"description": "member or group name (sandara) or a deviantart.com profile link"})


def _page_field(max_page, what):
    return PageField(max_page=max_page, metadata={"description": f"page number, from 1 ({what} per page)"})


# ---- deviations ----------------------------------------------------------------------

class DeviationsSearchSchema(BaseSchema):
    query = QueryField(metadata={"description": "search keywords"})
    page = _page_field(MAX_SEARCH_PAGE, "24 deviations")


class DeviationsDetailsSchema(BaseSchema):
    deviation = _deviation_field()


class DeviationsCommentsSchema(BaseSchema):
    deviation = _deviation_field()
    sort = DefaultedChoice(list(refs.COMMENT_SORTS), load_default="newest",
                           metadata={"description": "newest (default) or oldest"})
    cursor = CursorField(metadata={"description": "next_cursor of the previous answer; 50 comments per page"})


class DeviationsSimilarSchema(BaseSchema):
    deviation = _deviation_field()
    page = _page_field(MAX_BROWSE_PAGE, "24 deviations")


class DeviationsDailySchema(BaseSchema):
    date = DateField(bound="past", metadata={"description": "one day's Daily Deviations, as YYYY-MM-DD; "
                                                            "without it, the newest picks"})
    page = _page_field(MAX_BROWSE_PAGE, "24 deviations")


class DeviationsPopularSchema(BaseSchema):
    page = _page_field(MAX_POPULAR_PAGE, "24 deviations")


# ---- tags ----------------------------------------------------------------------------

class TagsDeviationsSchema(BaseSchema):
    tag = TagRefField(metadata={"description": "one tag without spaces (dragon, digitalart) or a deviantart.com tag link"})
    sort = DefaultedChoice(list(refs.TAG_SORTS), load_default="recommended",
                           metadata={"description": "recommended (default) or most_recent"})
    page = _page_field(MAX_TAG_PAGE, "24 deviations")


# ---- users ---------------------------------------------------------------------------

class UsersDetailsSchema(BaseSchema):
    username = _username_field()


class UsersDeviationsSchema(BaseSchema):
    username = _username_field()
    folder = FolderRefField(metadata={"description": "a gallery folder id or link, `scraps`, or `all` (default)"})
    sort = DefaultedChoice(list(refs.GALLERY_SORTS), load_default="newest",
                           metadata={"description": "newest (default), oldest or relevance"})
    query = QueryField(required=False, load_default=None, validate=_max_length(200),
                       metadata={"description": "keywords, to search inside the member's whole gallery"})
    page = _page_field(MAX_GALLERY_PAGE, "60 deviations")

    @validates_schema
    def _search_is_unsorted(self, data, **kwargs):
        # The site's gallery search takes neither a folder nor an order: asking for one would be ignored.
        if data.get("query"):
            if data.get("folder") != refs.ALL_FOLDER:
                raise ValidationError("A gallery search covers the whole gallery: leave `folder` out.", "folder")
            if data.get("sort") != "newest":
                raise ValidationError("A gallery search has no sort: leave `sort` out.", "sort")


class UsersFavouritesSchema(BaseSchema):
    username = _username_field()
    folder = FolderRefField(metadata={"description": "a favourites folder id or link, or `all` (default)"})
    page = _page_field(MAX_GALLERY_PAGE, "60 deviations")

    @validates_schema
    def _no_scraps(self, data, **kwargs):
        if data.get("folder") == refs.SCRAPS_FOLDER:
            raise ValidationError("Favourites have no scraps folder: a folder id, a folder link or `all`.", "folder")


class UsersFoldersSchema(BaseSchema):
    username = _username_field()
    type = DefaultedChoice(list(refs.FOLDER_TYPES), load_default="gallery",
                           metadata={"description": "gallery (default) or favourites"})
