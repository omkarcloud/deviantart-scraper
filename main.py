"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from deviantart import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # one artwork in full: image, title, description, tags, stats, file size and its artist
    save("deviations_details.json", run(schemas.DeviationsDetailsSchema, api.deviations_details, deviation='575525837'))

    # the first 24 artworks for a keyword, with the total number of results
    save("deviations_search.json", run(schemas.DeviationsSearchSchema, api.deviations_search, query='batman'))

    # the artwork's newest 50 comments and replies, with the cursor to the next page
    save("deviations_comments.json", run(schemas.DeviationsCommentsSchema, api.deviations_comments, deviation='575525837'))
