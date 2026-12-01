"""Validation and cleaning rules. Nothing is dropped silently: every rejected or altered row is
written to data/rejects/ with a reason, so data quality can be audited."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from src.config import get_logger

log = get_logger("validation")

CSM_RENAME = {
    "Movie": "movie_name", "Year": "year", "Ratings": "imdb_rating", "Genre": "genre_code", "Gross": "gross",
    "Budget": "budget", "Screens": "screens", "Sequel": "sequel", "Sentiment": "sentiment", "Views": "trailer_views",
    "Likes": "trailer_likes", "Dislikes": "trailer_dislikes", "Comments": "trailer_comments",
    "Aggregate Followers": "social_followers",
}
NUMERIC = ["year", "imdb_rating", "genre_code", "gross", "budget", "screens", "sequel", "sentiment",
           "trailer_views", "trailer_likes", "trailer_dislikes", "trailer_comments", "social_followers"]


def normalize_title(title: str) -> str:
    """Join key: lower-case, '&'->'and', strip punctuation/whitespace and a trailing year in brackets."""
    t = str(title or "").lower().strip()
    t = re.sub(r"\(\d{4}\)$", "", t).replace("&", "and")
    return re.sub(r"[^a-z0-9]", "", t)


def to_number(series: pd.Series) -> pd.Series:
    """Coerce '1,234', ' 12 ', '' and 'N/A' to floats; anything unparseable becomes NaN."""
    cleaned = series.astype(str).str.replace(",", "", regex=False).str.strip().replace({"": np.nan, "nan": np.nan, "N/A": np.nan})
    return pd.to_numeric(cleaned, errors="coerce")


def validate_csm(df: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, list[dict]]:
    """Returns (clean_df, rejects). Rules:
    1. required fields present (movie_name, year)
    2. numeric fields parse; negative counts are invalid -> set to NaN and logged (not dropped)
    3. year within configured range
    4. duplicates on (normalized title, year) -> keep the row with most trailer views, log the rest
    5. logical check: likes cannot exceed views (flagged, value kept as NaN)
    """
    vcfg = cfg["validation"]
    rejects: list[dict] = []
    df = df.rename(columns=CSM_RENAME).copy()
    df["movie_name"] = df["movie_name"].astype(str).str.strip().replace({"nan": np.nan, "": np.nan})
    for col in NUMERIC:
        if col in df:
            raw = df[col]
            df[col] = to_number(raw)
            bad = raw.notna() & raw.astype(str).str.strip().ne("") & df[col].isna()
            for idx in df.index[bad]:
                rejects.append({"row": int(idx), "movie": df.at[idx, "movie_name"], "field": col,
                                "value": str(raw.at[idx]), "reason": "malformed number -> NaN"})

    missing = df[vcfg["required_fields"]].isna().any(axis=1)
    for idx in df.index[missing]:
        rejects.append({"row": int(idx), "movie": df.at[idx, "movie_name"], "reason": "missing required field", "action": "dropped"})
    df = df[~missing]

    out_of_range = ~df["year"].between(vcfg["min_year"], vcfg["max_year"])
    for idx in df.index[out_of_range]:
        rejects.append({"row": int(idx), "movie": df.at[idx, "movie_name"], "reason": f"year {df.at[idx, 'year']} out of range", "action": "dropped"})
    df = df[~out_of_range]

    for col in vcfg["non_negative"]:
        neg = df[col] < 0
        for idx in df.index[neg]:
            rejects.append({"row": int(idx), "movie": df.at[idx, "movie_name"], "field": col, "value": float(df.at[idx, col]), "reason": "negative value -> NaN"})
        df.loc[neg, col] = np.nan

    impossible = df["trailer_likes"] > df["trailer_views"]
    for idx in df.index[impossible]:
        rejects.append({"row": int(idx), "movie": df.at[idx, "movie_name"], "reason": "likes > views -> likes set NaN"})
    df.loc[impossible, "trailer_likes"] = np.nan

    df["year"] = df["year"].astype(int)
    df["title_key"] = df["movie_name"].map(normalize_title)
    df = df.sort_values("trailer_views", ascending=False, na_position="last")
    dup = df.duplicated(["title_key", "year"], keep="first")
    for idx in df.index[dup]:
        rejects.append({"row": int(idx), "movie": df.at[idx, "movie_name"], "reason": "duplicate (title, year); kept row with most views", "action": "dropped"})
    df = df[~dup].sort_index()
    log.info("CSM validation: %s valid rows, %s issues logged", len(df), len(rejects))
    return df.reset_index(drop=True), rejects


def write_rejects(rejects: list[dict], rejects_dir: Path, stage: str) -> Path:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    path = rejects_dir / f"{stage}_{ts}.jsonl"
    with path.open("w") as f:
        for r in rejects:
            f.write(json.dumps(r, default=str) + "\n")
    return path
