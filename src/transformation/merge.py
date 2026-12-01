"""Join CSM engagement/outcome data with TMDB metadata and build the canonical movie record."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from src.config import get_logger
from src.transformation.validate import normalize_title

log = get_logger("merge")


def _names(js: str, key: str = "name") -> list[str]:
    try:
        return [d[key] for d in json.loads(js)]
    except (TypeError, ValueError, KeyError):
        return []


def prepare_tmdb(movies: pd.DataFrame, credits: pd.DataFrame, top_cast_n: int) -> pd.DataFrame:
    movies = movies.copy()
    movies["release_date"] = pd.to_datetime(movies["release_date"], errors="coerce")
    movies["release_year"] = movies["release_date"].dt.year
    movies["genres_list"] = movies["genres"].map(_names)
    movies["title_key"] = movies["title"].map(normalize_title)

    credits = credits.rename(columns={"movie_id": "id"}).copy()
    credits["cast_list"] = credits["cast"].map(lambda js: [c["name"] for c in sorted(json.loads(js), key=lambda c: c.get("order", 99))][:top_cast_n] if isinstance(js, str) else [])
    credits["director"] = credits["crew"].map(lambda js: next((c["name"] for c in json.loads(js) if c.get("job") == "Director"), None) if isinstance(js, str) else None)
    # Full cast (for star_power history) kept separately; not stored on each record.
    credits["cast_all"] = credits["cast"].map(lambda js: [c["name"] for c in json.loads(js)][:10] if isinstance(js, str) else [])
    return movies.merge(credits[["id", "cast_list", "cast_all", "director"]], on="id", how="left")


def match(csm: pd.DataFrame, tmdb: pd.DataFrame, year_tol: int) -> tuple[pd.DataFrame, list[dict]]:
    """Left-join on normalized title, then keep the TMDB candidate whose release year is closest to
    the CSM year (within tolerance). Unmatched CSM rows are kept (metadata NaN) and logged."""
    cand = csm.merge(tmdb, on="title_key", how="left", suffixes=("", "_tmdb"))
    cand["year_gap"] = (cand["release_year"] - cand["year"]).abs()
    cand.loc[cand["year_gap"] > year_tol, [c for c in tmdb.columns if c != "title_key"]] = np.nan
    cand = cand.sort_values(["title_key", "year", "year_gap"], na_position="last").drop_duplicates(["title_key", "year"])
    issues = [{"movie": r.movie_name, "year": int(r.year), "reason": "no TMDB match within year tolerance; metadata left missing"}
              for r in cand.itertuples() if pd.isna(r.id)]
    log.info("matched %s/%s CSM titles to TMDB", int(cand["id"].notna().sum()), len(cand))
    return cand.reset_index(drop=True), issues


def to_canonical(df: pd.DataFrame, source_versions: dict) -> pd.DataFrame:
    """Canonical schema required by the brief, plus lineage fields."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = pd.DataFrame({
        "movie_id": [f"tmdb_{int(i)}" if pd.notna(i) else f"csm_{k}_{y}" for i, k, y in zip(df["id"], df["title_key"], df["year"])],
        "tmdb_id": df["id"],
        "movie_name": df["movie_name"],
        "release_date": df["release_date"].dt.strftime("%Y-%m-%d").where(df["release_date"].notna(), None),
        "year": df["year"],
        "genre": df["genres_list"].map(lambda g: g if isinstance(g, list) else []),
        "primary_genre": df["genres_list"].map(lambda g: g[0] if isinstance(g, list) and g else None),
        "language": df["original_language"],
        "cast": df["cast_list"].map(lambda c: c if isinstance(c, list) else []),
        "director": df["director"],
        "imdb_rating": df["imdb_rating"],
        "num_votes": df["vote_count"],          # TMDB vote count (IMDb vote counts are not openly licensed)
        "tmdb_vote_average": df["vote_average"],
        "tmdb_popularity": df["popularity"],
        "trailer_views": df["trailer_views"],
        "trailer_likes": df["trailer_likes"],
        "trailer_dislikes": df["trailer_dislikes"],
        "trailer_comments": df["trailer_comments"],
        "social_followers": df["social_followers"],
        "budget": df["budget"], "gross": df["gross"], "screens": df["screens"],
        "sequel": df["sequel"], "sentiment": df["sentiment"],
        "source": [["csm_uci", "tmdb_5000"] if pd.notna(i) else ["csm_uci"] for i in df["id"]],
        "source_versions": [source_versions] * len(df),
        "ingestion_timestamp": now,
        "updated_at": now,
    })
    return out
