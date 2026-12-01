import numpy as np
import pandas as pd
import pytest

from src.config import load_config
from src.features.build import buzz_score, engagement_rate, holiday_flag
from src.transformation.validate import normalize_title, validate_csm


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def test_engagement_rate_handles_zero_and_missing_views():
    likes = pd.Series([10, 5, 3, np.nan])
    views = pd.Series([1000, 0, np.nan, 100])
    er = engagement_rate(likes, views)
    assert er.iloc[0] == pytest.approx(0.01)
    assert er.iloc[1:].isna().all()          # no ZeroDivision, no inf, missing stays missing


def test_title_normalisation_joins_variants():
    assert normalize_title("Fast & Furious 7") == normalize_title("fast and furious 7")
    assert normalize_title("Annie (2014)") == normalize_title("Annie")


def _row(**kw):
    base = {"Movie": "X", "Year": "2014", "Ratings": "6", "Genre": "1", "Gross": "10", "Budget": "5", "Screens": "10",
            "Sequel": "1", "Sentiment": "0", "Views": "100", "Likes": "10", "Dislikes": "1", "Comments": "2", "Aggregate Followers": "5"}
    return base | kw


def test_validation_logs_instead_of_silently_dropping(cfg):
    raw = pd.DataFrame([
        _row(Movie="Good"),
        _row(Movie="Good", Views="50"),          # duplicate -> keep the one with more views
        _row(Movie=""),                          # missing required -> dropped + logged
        _row(Movie="Neg", Views="-5"),           # negative -> NaN + logged, row kept
        _row(Movie="Bad", Likes="1,2x"),         # malformed number -> NaN + logged
        _row(Movie="Odd", Likes="500"),          # likes > views -> likes NaN + logged
    ], dtype=str)
    clean, rejects = validate_csm(raw, cfg)
    assert set(clean["movie_name"]) == {"Good", "Neg", "Bad", "Odd"}
    assert clean.loc[clean.movie_name == "Good", "trailer_views"].item() == 100
    assert pd.isna(clean.loc[clean.movie_name == "Neg", "trailer_views"].item())
    assert pd.isna(clean.loc[clean.movie_name == "Odd", "trailer_likes"].item())
    reasons = " ".join(r["reason"] for r in rejects)
    for word in ["duplicate", "missing required", "negative", "malformed", "likes > views"]:
        assert word in reasons


def test_holiday_flag_uses_configured_windows(cfg):
    d = pd.Series(pd.to_datetime(["2014-12-25", "2014-11-26", "2014-03-10", None]))
    assert holiday_flag(d, cfg["features"]["holiday_windows"]).tolist()[:3] == [1.0, 1.0, 0.0]


def test_buzz_score_reweights_missing_signals(cfg):
    df = pd.DataFrame({"trailer_views": [10, 1000, 100], "trailer_likes": [1, 100, 10],
                       "trailer_comments": [1, 50, 5], "social_followers": [np.nan, 10_000, 100]})
    s = buzz_score(df, cfg["features"]["buzz_weights"])
    assert s.between(0, 100).all() and s.iloc[1] == s.max() and not s.isna().any()


def test_upsert_is_rerun_safe_and_incremental():
    import mongomock
    from src.database import mongo
    db = mongomock.MongoClient()["t"]
    docs = [{"_id": "m1", "buzz_score": 50.0, "updated_at": "t0"}, {"_id": "m2", "buzz_score": 60.0, "updated_at": "t0"}]
    assert mongo.upsert(db, "c", docs)["upserted"] == 2
    again = mongo.upsert(db, "c", [dict(d, updated_at="t1") for d in docs])   # same content, new run
    assert again["unchanged"] == 2 and db.c.count_documents({}) == 2
    assert db.c.find_one({"_id": "m1"})["updated_at"] == "t0"                    # untouched -> not 'changed'
    changed = mongo.upsert(db, "c", [{"_id": "m1", "buzz_score": 55.0, "updated_at": "t2"}])
    assert changed["modified"] == 1 and db.c.find_one({"_id": "m1"})["updated_at"] == "t2"
