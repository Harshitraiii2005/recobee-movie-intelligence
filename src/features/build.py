"""Explainable buzz features. Every feature is documented in FEATURES below (also shown in the
dashboard), and none uses information from after the release date except where explicitly marked
as an outcome (gross, roi, hit, ratings) — those are never model inputs."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

FEATURES = {
    "engagement_rate": "trailer_likes / trailer_views; NaN when views are 0 or missing (never divide by zero).",
    "like_ratio": "trailer_likes / (likes + dislikes): share of positive reactions; NaN if both are 0/missing.",
    "comments_per_1k_views": "trailer_comments per 1,000 trailer views: conversation intensity.",
    "buzz_score": "0-100. Weighted average of percentile ranks of log(views), log(likes), log(comments) and "
                  "log(cast social followers); weights in config. Missing components are dropped and the "
                  "remaining weights re-normalised, so a missing signal does not count as zero.",
    "star_power": "Mean over the top-3 billed cast of log(1 + number of earlier films in TMDB 5000 the actor "
                  "appeared in, released BEFORE this film). Only uses pre-release history (no leakage). "
                  "Limitation: TMDB 5000 is a sample, so careers are undercounted; ignores fame outside film.",
    "star_prior_rating": "Mean TMDB rating of the cast's earlier films (pre-release only). NaN if no history.",
    "release_month": "Month of the TMDB release date (1-12).",
    "is_holiday_release": "1 if the release date falls in a configured US holiday window (see config.yaml).",
    "is_sequel": "1 if CSM 'Sequel' > 1 (franchise instalment).",
    "log_budget": "log10 of production budget (USD); known before release.",
    "screens": "Opening screen count (US), known at release.",
    "roi": "OUTCOME (post-release): gross / budget. Never a model input.",
    "hit": "OUTCOME (post-release): 1 if roi >= hit_roi (default 2.0). Model target.",
}


def _safe_div(a: pd.Series, b: pd.Series) -> pd.Series:
    a, b = a.astype(float), b.astype(float)
    return (a / b).where((b > 0) & a.notna() & b.notna())


def engagement_rate(likes: pd.Series, views: pd.Series) -> pd.Series:
    return _safe_div(likes, views)


def holiday_flag(release_date: pd.Series, windows: list[dict]) -> pd.Series:
    def is_holiday(d) -> float:
        if pd.isna(d):
            return np.nan
        for w in windows:
            start, end = date(d.year, *w["from"]), date(d.year, *w["to"])
            if start <= d.date() <= end:
                return 1.0
        return 0.0
    return pd.to_datetime(release_date).map(is_holiday)


def buzz_score(df: pd.DataFrame, weights: dict) -> pd.Series:
    comps = {
        "views": np.log1p(df["trailer_views"]),
        "likes": np.log1p(df["trailer_likes"]),
        "comments": np.log1p(df["trailer_comments"]),
        "followers": np.log1p(df["social_followers"]),
    }
    ranks = pd.DataFrame({k: v.rank(pct=True) for k, v in comps.items()})
    w = pd.Series(weights, dtype=float)
    avail = ranks.notna().astype(float) * w
    score = (ranks.fillna(0) * w).sum(axis=1) / avail.sum(axis=1)
    return (100 * score).where(avail.sum(axis=1) > 0).round(1)


def buzz_reference(df: pd.DataFrame) -> dict:
    """Sorted raw values of the four buzz signals across the full dataset. The Lambda ranks new uploads
    against this fixed distribution, so a cloud buzz_score is on the same 0-100 scale as the local one
    instead of being relative to whatever else is in the uploaded file (a 1-row file would score 100).
    Raw values are enough: percentile ranks are unchanged by the monotonic log1p transform."""
    cols = ["trailer_views", "trailer_likes", "trailer_comments", "social_followers"]
    return {c: sorted(float(v) for v in df[c].dropna()) for c in cols}


def star_power(df: pd.DataFrame, tmdb_full: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Pre-release cast history from the whole TMDB 5000 catalogue."""
    hist = tmdb_full[["release_date", "vote_average", "cast_all"]].dropna(subset=["release_date"]).explode("cast_all")
    hist = hist.dropna(subset=["cast_all"])
    by_actor = {a: g.sort_values("release_date") for a, g in hist.groupby("cast_all")}
    sp, pr = [], []
    for cast, rel in zip(df["cast"], pd.to_datetime(df["release_date"])):
        if not cast or pd.isna(rel):
            sp.append(np.nan); pr.append(np.nan); continue
        counts, ratings = [], []
        for actor in cast:
            g = by_actor.get(actor)
            prior = g[g["release_date"] < rel] if g is not None else pd.DataFrame(columns=["vote_average"])
            counts.append(np.log1p(len(prior)))
            if len(prior):
                ratings.append(prior["vote_average"].mean())
        sp.append(float(np.mean(counts)))
        pr.append(float(np.mean(ratings)) if ratings else np.nan)
    return pd.Series(sp, index=df.index).round(3), pd.Series(pr, index=df.index).round(2)


def build_features(df: pd.DataFrame, tmdb_full: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    f = df.copy()
    fc = cfg["features"]
    f["engagement_rate"] = engagement_rate(f["trailer_likes"], f["trailer_views"]).round(5)
    f["like_ratio"] = _safe_div(f["trailer_likes"], f["trailer_likes"] + f["trailer_dislikes"]).round(4)
    f["comments_per_1k_views"] = (1000 * _safe_div(f["trailer_comments"], f["trailer_views"])).round(3)
    f["buzz_score"] = buzz_score(f, fc["buzz_weights"])
    f["star_power"], f["star_prior_rating"] = star_power(f, tmdb_full)
    rd = pd.to_datetime(f["release_date"])
    f["release_month"] = rd.dt.month
    f["is_holiday_release"] = holiday_flag(rd, fc["holiday_windows"])
    f["is_sequel"] = (f["sequel"] > 1).astype(float).where(f["sequel"].notna())
    f["log_budget"] = np.log10(f["budget"].where(f["budget"] > 0)).round(3)
    f["roi"] = _safe_div(f["gross"], f["budget"]).round(3)
    f["hit"] = (f["roi"] >= cfg["model"]["hit_roi"]).astype(float).where(f["roi"].notna())
    f["buzz_rank"] = f["buzz_score"].rank(ascending=False, method="min")
    return f
