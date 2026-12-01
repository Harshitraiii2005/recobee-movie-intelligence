"""MongoDB data layer.

Collections
- movies_raw      one document per source row, as ingested (+ source, ingestion_timestamp). _id = "<source>:<row key>"
- movie_features  one document per movie (canonical record + derived features + model score). _id = movie_id

Writes are upserts keyed on _id, so re-running the pipeline never creates duplicates.
Connection: MONGO_URI (Atlas free tier or local mongod). If unset, an in-memory mongomock database is
used so the project runs anywhere; the same code path and queries run against real MongoDB.
"""
from __future__ import annotations

import hashlib
import json

import math

import pandas as pd
from pymongo import ASCENDING, DESCENDING, UpdateOne

from src.config import get_logger

log = get_logger("mongo")

INDEXES = {
    "movie_features": [
        ([("release_date", DESCENDING)], {}),
        ([("language", ASCENDING), ("release_month", ASCENDING)], {}),
        ([("genre", ASCENDING)], {}),            # multikey index on the genre array
        ([("buzz_score", DESCENDING)], {}),      # leaderboard sort
        ([("updated_at", ASCENDING)], {}),       # incremental reads by watermark
    ],
    "movies_raw": [([("source", ASCENDING), ("ingestion_timestamp", DESCENDING)], {})],
}


def get_db(cfg: dict):
    uri = cfg["mongo"].get("uri")
    if uri:
        from pymongo import MongoClient
        client = MongoClient(uri, serverSelectionTimeoutMS=8000)
        client.admin.command("ping")
        log.info("connected to MongoDB at %s", uri.split("@")[-1])
    else:
        import mongomock
        client = mongomock.MongoClient()
        log.info("MONGO_URI not set: using in-memory mongomock (same API)")
    return client[cfg["mongo"]["database"]]


def _clean(v):
    if isinstance(v, float) and math.isnan(v):
        return None
    if hasattr(v, "item") and not isinstance(v, (list, dict, str)):
        try:
            return v.item()
        except (ValueError, AttributeError):
            return v
    return v


def df_to_docs(df: pd.DataFrame, id_col: str) -> list[dict]:
    return [{k: _clean(v) for k, v in rec.items()} | {"_id": rec[id_col]} for rec in df.to_dict("records")]


def ensure_indexes(db) -> None:
    for coll, specs in INDEXES.items():
        for keys, opts in specs:
            db[coll].create_index(keys, **opts)


VOLATILE = {"ingestion_timestamp", "updated_at", "content_hash"}


def content_hash(doc: dict) -> str:
    body = {k: v for k, v in doc.items() if k not in VOLATILE}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:20]


def upsert(db, collection: str, docs: list[dict]) -> dict:
    """Incremental, rerun-safe upsert keyed on _id.
    A document is written only if it is new or its content hash changed; unchanged documents keep their
    original updated_at, so `changed_since(watermark)` returns only real changes."""
    if not docs:
        return {"matched": 0, "upserted": 0, "modified": 0, "unchanged": 0}
    coll = db[collection]
    existing = {d["_id"]: d.get("content_hash") for d in coll.find({"_id": {"$in": [d["_id"] for d in docs]}}, {"content_hash": 1})}
    todo = []
    for d in docs:
        d = dict(d, content_hash=content_hash(d))
        if existing.get(d["_id"]) != d["content_hash"]:
            todo.append(d)
    stats = {"matched": 0, "upserted": 0, "modified": 0, "unchanged": len(docs) - len(todo)}
    if not todo:
        return stats
    if type(coll).__module__.startswith("mongomock"):
        # mongomock's bulk_write lags behind recent pymongo; same semantics, one call per doc.
        for d in todo:
            r = coll.update_one({"_id": d["_id"]}, {"$set": d}, upsert=True)
            stats["matched"] += r.matched_count
            stats["modified"] += r.modified_count
            stats["upserted"] += int(r.upserted_id is not None)
        return stats
    res = coll.bulk_write([UpdateOne({"_id": d["_id"]}, {"$set": d}, upsert=True) for d in todo], ordered=False)
    stats.update(matched=res.matched_count, upserted=len(res.upserted_ids), modified=res.modified_count)
    return stats


# ---- Example queries (also used by the dashboard / README) ----

def top_buzz(db, n=10, language=None):
    q = {"buzz_score": {"$ne": None}}
    if language:
        q["language"] = language
    return list(db.movie_features.find(q, {"_id": 0, "movie_name": 1, "buzz_score": 1, "release_date": 1}).sort("buzz_score", -1).limit(n))


def holiday_releases_by_genre(db, genre: str):
    return list(db.movie_features.find({"genre": genre, "is_holiday_release": 1},
                                       {"_id": 0, "movie_name": 1, "release_date": 1, "buzz_score": 1}).sort("release_date", 1))


def genre_buzz_aggregation(db):
    """Aggregation: average buzz, engagement and hit-rate per genre (genre array unwound)."""
    pipeline = [
        {"$match": {"buzz_score": {"$ne": None}}},
        {"$unwind": "$genre"},
        {"$group": {"_id": "$genre", "movies": {"$sum": 1}, "avg_buzz": {"$avg": "$buzz_score"},
                    "avg_engagement_rate": {"$avg": "$engagement_rate"}, "hit_rate": {"$avg": "$hit"}}},
        {"$match": {"movies": {"$gte": 5}}},
        {"$sort": {"avg_buzz": -1}},
    ]
    return list(db.movie_features.aggregate(pipeline))


def monthly_buzz_aggregation(db):
    return list(db.movie_features.aggregate([
        {"$match": {"release_month": {"$ne": None}}},
        {"$group": {"_id": "$release_month", "movies": {"$sum": 1}, "avg_buzz": {"$avg": "$buzz_score"}}},
        {"$sort": {"_id": 1}},
    ]))


def changed_since(db, watermark: str):
    """Incremental read: documents updated after the last processed watermark."""
    return list(db.movie_features.find({"updated_at": {"$gt": watermark}}, {"_id": 1}))


if __name__ == "__main__":
    # Evidence that the configured MongoDB (Atlas when MONGO_URI is set) holds the data: server version, counts,
    # indexes and the incremental read. Run after `python -m src.pipeline`; never records the URI or credentials.
    from datetime import datetime, timezone

    from src.config import load_config

    cfg = load_config()
    db = get_db(cfg)
    wm = json.loads((cfg["paths"]["processed_dir"] / "_watermark.json").read_text())["last_run"]
    evidence = {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "backend": "mongomock" if type(db).__module__.startswith("mongomock") else "MongoDB " + db.client.server_info()["version"],
        "host": cfg["mongo"]["uri"].split("@")[-1].split("/")[0] if cfg["mongo"]["uri"] else None,
        "database": db.name,
        "counts": {c: db[c].count_documents({}) for c in (cfg["mongo"]["raw_collection"], cfg["mongo"]["processed_collection"])},
        "indexes": {c: sorted(db[c].index_information()) for c in INDEXES},
        "top3_buzz_en": [d["movie_name"] for d in top_buzz(db, 3, "en")],
        f"changed_since_last_run_{wm}": len(changed_since(db, wm)),
    }
    out = cfg["paths"]["reports_dir"] / "mongo_atlas_check.json"
    out.write_text(json.dumps(evidence, indent=1))
    print(json.dumps(evidence, indent=1))
