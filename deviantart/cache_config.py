"""Cache TTL per /deviantart/* endpoint (cache.py, keyed on the validated
params). Counts on a deviation (views, favourites) move all day, lists
reorder as new art is published; nothing here is worth serving a day old.
"""
from datetime import timedelta

# Keyword search: the ranking is steady, new uploads join slowly.
SEARCH_CACHE = timedelta(hours=6)
# A tag sorted by most recent gets new rows every minute; recommended reorders slowly. One TTL for both.
TAG_CACHE = timedelta(hours=1)
# Daily Deviations are picked once a day.
DAILY_CACHE = timedelta(hours=3)
# "More like this" of a deviation changes little.
SIMILAR_CACHE = timedelta(hours=24)
# The home feed is re-ranked through the day.
POPULAR_CACHE = timedelta(hours=1)
# One row per deviation id: the parsed record; its counts move through the day.
DEVIATION_CACHE = timedelta(hours=6)
# An id's member name and kind (the /deviation/<id> redirect) never change.
DEVIATION_REF_CACHE = timedelta(days=30)
# New comments arrive on active deviations.
COMMENTS_CACHE = timedelta(hours=1)
# A profile's bio and counts move slowly.
PROFILE_CACHE = timedelta(hours=12)
# A gallery or favourites page changes when the member posts or collects.
GALLERY_CACHE = timedelta(hours=3)
# Folders are rearranged rarely.
FOLDERS_CACHE = timedelta(hours=12)
