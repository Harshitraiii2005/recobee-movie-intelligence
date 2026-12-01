"""Lambda handler tests: pure validation/feature logic + an end-to-end run against a mocked S3 (moto)."""
import csv
import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cloud" / "aws" / "lambda_processor"))
handler = importlib.import_module("handler")


def test_validate_logs_and_nulls_bad_values():
    rows = [{"Movie": "A", "Year": "2015", "Views": "-5", "Likes": "abc", "Dislikes": "1", "Comments": "2"},
            {"Movie": "", "Year": "2015"},
            {"Movie": "B", "Year": "1800"}]
    clean, rejects = handler.validate(rows)
    assert [r["movie_name"] for r in clean] == ["A"]
    assert clean[0]["trailer_views"] is None and clean[0]["trailer_likes"] is None
    reasons = {r["reason"] for r in rejects}
    assert {"negative", "malformed number", "missing movie_name", "missing/out of range"} <= reasons


def test_features_safe_division_and_buzz():
    rows = [dict(movie_name=n, trailer_views=v, trailer_likes=lk, trailer_dislikes=1.0, trailer_comments=1.0,
                 social_followers=f, sequel=1.0, gross=g, budget=b)
            for n, v, lk, f, g, b in [("x", 0.0, 0.0, None, 10.0, 0.0), ("y", 100.0, 10.0, 5.0, 30.0, 10.0)]]
    out = handler.features(rows)
    assert out[0]["engagement_rate"] is None and out[0]["roi"] is None  # division by zero -> null, not 0/inf
    assert out[1]["engagement_rate"] == pytest.approx(0.1) and out[1]["hit"] == 1.0
    assert out[1]["buzz_score"] > out[0]["buzz_score"]


def test_buzz_uses_reference_scale_not_batch():
    """With the shipped buzz_reference.json the Lambda reproduces the local pipeline's buzz_score exactly,
    and a 1-row upload is scored on the full-data scale (batch ranking would give it 100)."""
    assert handler.BUZZ_REFERENCE is not None, "run `python -m src.pipeline` to write buzz_reference.json"
    local = {(handler.title_key(r["movie_name"]), r["year"]): r["buzz_score"]
             for r in json.loads((ROOT / "data/processed/movie_features.json").read_text())}
    rows = list(csv.DictReader((ROOT / "cloud/aws/sample_data/csm_sample_40.csv").open()))
    pairs = [(r["buzz_score"], local[k]) for r in handler.features(handler.validate(rows)[0])
             if (k := (handler.title_key(r["movie_name"]), r["year"])) in local]
    assert len(pairs) == 40 and all(abs(a - b) < 0.05 for a, b in pairs)
    one = handler.features(handler.validate(rows[:1])[0])[0]
    assert one["buzz_score"] == local[(handler.title_key(one["movie_name"]), one["year"])] < 100


def test_end_to_end_mocked_s3_and_idempotency(monkeypatch):
    boto3 = pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing"); monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with moto.mock_aws():
        s3 = boto3.client("s3", region_name="ap-south-1")
        s3.create_bucket(Bucket="recobee-test", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        s3.put_bucket_versioning(Bucket="recobee-test", VersioningConfiguration={"Status": "Enabled"})
        body = (ROOT / "cloud/aws/sample_data/csm_sample_40.csv").read_bytes()
        vid = s3.put_object(Bucket="recobee-test", Key="raw/csm/sample.csv", Body=body)["VersionId"]
        handler._s3 = s3
        event = {"Records": [{"s3": {"bucket": {"name": "recobee-test"}, "object": {"key": "raw/csm/sample.csv", "versionId": vid}}}]}
        r1 = handler.lambda_handler(event, None)["results"][0]
        assert r1["status"] == "processed" and r1["rows_out"] == 41 and r1["rejects"] >= 3
        doc = json.loads(s3.get_object(Bucket="recobee-test", Key=r1["output"])["Body"].read())
        assert doc["meta"]["source_version"] == vid and all("buzz_score" in d for d in doc["records"])
        assert doc["meta"]["buzz_scale"] == "reference"
        assert handler.lambda_handler(event, None)["results"][0]["status"] == "skipped"  # re-delivery is a no-op
        handler._s3 = None
