"""AWS Lambda: S3 raw upload -> validate -> features -> processed JSON in S3.

Trigger : s3:ObjectCreated:* on  s3://<bucket>/raw/csm/*.csv
Output  : s3://<bucket>/processed/csm/<stem>__<version>.json      (clean rows + features)
          s3://<bucket>/rejects/csm/<stem>__<version>.jsonl       (row-level rejection log)
Runtime : Python 3.12, standard library + boto3 (bundled in the Lambda runtime) -> no layers, tiny zip.

Design choices
- Idempotent: output key is derived from the input object's VersionId (or ETag), and the function
  exits early if that output already exists. S3 delivers events at least once and Lambda retries
  async failures, so re-delivery must not create duplicates.
- Same validation rules and feature definitions as the local pipeline (src/transformation/validate.py,
  src/features/build.py), re-implemented without pandas to keep the package small (cold start ~200 ms).
- buzz_score ranks each signal against buzz_reference.json (the full dataset's distribution, written by
  `python -m src.pipeline` and shipped in the zip), so cloud and local scores share one 0-100 scale. Without
  the file it falls back to ranking within the uploaded batch (then a 1-row upload would always score 100).
- Structured JSON logs (one line per event) -> CloudWatch Logs Insights can query them.
- Errors are raised (not swallowed) so Lambda's async retry (2 attempts) and the SQS dead-letter
  queue capture failed events.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import time
import urllib.parse
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone
from pathlib import Path

RENAME = {
    "Movie": "movie_name", "Year": "year", "Ratings": "imdb_rating", "Genre": "genre_code", "Gross": "gross",
    "Budget": "budget", "Screens": "screens", "Sequel": "sequel", "Sentiment": "sentiment", "Views": "trailer_views",
    "Likes": "trailer_likes", "Dislikes": "trailer_dislikes", "Comments": "trailer_comments",
    "Aggregate Followers": "social_followers",
}
NUMERIC = [c for c in RENAME.values() if c != "movie_name"]
NON_NEGATIVE = ["gross", "budget", "screens", "trailer_views", "trailer_likes", "trailer_dislikes", "trailer_comments", "social_followers"]
BUZZ_WEIGHTS = json.loads(os.getenv("BUZZ_WEIGHTS", '{"trailer_views": 0.35, "trailer_likes": 0.25, "trailer_comments": 0.20, "social_followers": 0.20}'))
MIN_YEAR, MAX_YEAR = int(os.getenv("MIN_YEAR", "1950")), int(os.getenv("MAX_YEAR", "2030"))
OUTPUT_PREFIX = os.getenv("OUTPUT_PREFIX", "processed/")
REJECT_PREFIX = os.getenv("REJECT_PREFIX", "rejects/")
HIT_ROI = float(os.getenv("HIT_ROI", "2.0"))


def _load_buzz_reference(path: Path = Path(__file__).with_name("buzz_reference.json")) -> dict | None:
    """{signal: sorted log1p values} from the shipped reference, or None (= rank within the batch)."""
    if not path.exists():
        return None
    return {k: sorted(math.log1p(v) for v in vals) for k, vals in json.loads(path.read_text())["values"].items()}


BUZZ_REFERENCE = _load_buzz_reference()  # loaded once per cold start
_s3 = None


def s3():
    global _s3
    if _s3 is None:
        import boto3
        _s3 = boto3.client("s3")
    return _s3


def log(level: str, msg: str, **kw):
    print(json.dumps({"level": level, "msg": msg, "ts": datetime.now(timezone.utc).isoformat(), **kw}, default=str))


# ---------------------------------------------------------------- pure functions (unit tested)
def title_key(title: str) -> str:
    t = re.sub(r"\(\d{4}\)$", "", str(title or "").lower().strip()).replace("&", "and")
    return re.sub(r"[^a-z0-9]", "", t)


def to_number(v):
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if s in {"", "nan", "NaN", "N/A", "null", "None"}:
        return None
    try:
        x = float(s)
    except ValueError:
        return "BAD"
    return x if math.isfinite(x) else "BAD"


def safe_div(a, b):
    return None if a is None or b in (None, 0) else a / b


def validate(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Returns (clean_rows, rejects). Rejects carry row number, field and reason; nothing silent."""
    clean, rejects = [], []
    missing_cols = [c for c in ("Movie", "Year") if rows and c not in rows[0]]
    if missing_cols:
        raise ValueError(f"schema: required columns missing {missing_cols}")
    for i, raw in enumerate(rows, start=2):  # row 1 is the header
        r = {RENAME.get(k.strip(), k.strip()): v for k, v in raw.items() if k is not None}
        name = (r.get("movie_name") or "").strip()
        if not name:
            rejects.append({"row": i, "reason": "missing movie_name", "action": "dropped"}); continue
        out = {"movie_name": name}
        for c in NUMERIC:
            x = to_number(r.get(c))
            if x == "BAD":
                rejects.append({"row": i, "movie": name, "field": c, "value": r.get(c), "reason": "malformed number", "action": "set null"})
                x = None
            if x is not None and c in NON_NEGATIVE and x < 0:
                rejects.append({"row": i, "movie": name, "field": c, "value": x, "reason": "negative", "action": "set null"})
                x = None
            out[c] = x
        if out["year"] is None or not (MIN_YEAR <= out["year"] <= MAX_YEAR):
            rejects.append({"row": i, "movie": name, "field": "year", "value": r.get("year"), "reason": "missing/out of range", "action": "dropped"}); continue
        out["year"] = int(out["year"])
        if out["trailer_likes"] is not None and out["trailer_views"] is not None and out["trailer_likes"] > out["trailer_views"]:
            rejects.append({"row": i, "movie": name, "field": "trailer_likes", "value": out["trailer_likes"], "reason": "likes > views", "action": "set null"})
            out["trailer_likes"] = None
        out["movie_id"] = f"csm_{title_key(name)}_{out['year']}"
        clean.append(out)
    # de-duplicate on movie_id, keep the row with most trailer views (latest snapshot)
    best: dict[str, dict] = {}
    for r in clean:
        prev = best.get(r["movie_id"])
        if prev is None or (r["trailer_views"] or -1) > (prev["trailer_views"] or -1):
            if prev is not None:
                rejects.append({"movie": prev["movie_name"], "reason": "duplicate movie_id", "action": "dropped (kept higher views)"})
            best[r["movie_id"]] = r
        else:
            rejects.append({"movie": r["movie_name"], "reason": "duplicate movie_id", "action": "dropped (kept higher views)"})
    return list(best.values()), rejects


def pct_rank(values: list, reference: list | None = None) -> list:
    """Average-rank percentile in (0, 1]; None stays None.
    reference=None ranks within `values` (same as pandas rank(pct=True)). Otherwise each value is ranked
    against the sorted `reference`: (count below + (ties + 1) / 2) / n, the same formula, so a value that
    appears in the reference gets exactly the percentile the local pipeline gave it."""
    ref = sorted(v for v in values if v is not None) if reference is None else reference
    n = len(ref)
    out = []
    for v in values:
        if v is None or n == 0:
            out.append(None); continue
        lo, hi = bisect_left(ref, v), bisect_right(ref, v)
        out.append((lo + (hi - lo + 1) / 2) / n)
    return out


def features(rows: list[dict]) -> list[dict]:
    ref = BUZZ_REFERENCE or {}
    ranks = {k: pct_rank([math.log1p(r[k]) if r[k] is not None else None for r in rows], ref.get(k)) for k in BUZZ_WEIGHTS}
    for i, r in enumerate(rows):
        r["engagement_rate"] = safe_div(r["trailer_likes"], r["trailer_views"])
        tot = None if r["trailer_likes"] is None or r["trailer_dislikes"] is None else r["trailer_likes"] + r["trailer_dislikes"]
        r["like_ratio"] = safe_div(r["trailer_likes"], tot)
        cpk = safe_div(r["trailer_comments"], r["trailer_views"])
        r["comments_per_1k_views"] = None if cpk is None else 1000 * cpk
        num = sum(BUZZ_WEIGHTS[k] * ranks[k][i] for k in BUZZ_WEIGHTS if ranks[k][i] is not None)
        den = sum(BUZZ_WEIGHTS[k] for k in BUZZ_WEIGHTS if ranks[k][i] is not None)
        r["buzz_score"] = round(100 * num / den, 1) if den else None
        r["is_sequel"] = None if r["sequel"] is None else float(r["sequel"] > 1)
        roi = safe_div(r["gross"], r["budget"])
        r["roi"] = None if roi is None else round(roi, 3)
        r["hit"] = None if roi is None else float(roi >= HIT_ROI)
    ordered = sorted((r for r in rows if r["buzz_score"] is not None), key=lambda r: -r["buzz_score"])
    for rank, r in enumerate(ordered, start=1):
        r["buzz_rank"] = rank
    return rows


# ---------------------------------------------------------------- Lambda entry point
def _exists(bucket: str, key: str) -> bool:
    try:
        s3().head_object(Bucket=bucket, Key=key)
        return True
    except Exception as e:  # botocore ClientError 404
        if getattr(e, "response", {}).get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def process_object(bucket: str, key: str, version: str | None) -> dict:
    t0 = time.time()
    obj = s3().get_object(Bucket=bucket, Key=key, **({"VersionId": version} if version else {}))
    tag = (version or obj["ETag"].strip('"'))[:16]
    stem = key.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    sub = key[len("raw/"):].rsplit("/", 1)[0] if key.startswith("raw/") and "/" in key[4:] else "misc"
    out_key = f"{OUTPUT_PREFIX}{sub}/{stem}__{tag}.json"
    rej_key = f"{REJECT_PREFIX}{sub}/{stem}__{tag}.jsonl"
    if _exists(bucket, out_key):
        log("INFO", "already processed, skipping (idempotent)", input=key, output=out_key)
        return {"status": "skipped", "output": out_key}

    body = obj["Body"].read().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(body)))
    clean, rejects = validate(rows)
    feats = features(clean)
    meta = {"source_bucket": bucket, "source_key": key, "source_version": version, "etag": obj["ETag"].strip('"'),
            "processed_at": datetime.now(timezone.utc).isoformat(), "rows_in": len(rows), "rows_out": len(feats),
            "rejects": len(rejects), "buzz_scale": "reference" if BUZZ_REFERENCE else "batch",
            "processor": os.getenv("AWS_LAMBDA_FUNCTION_NAME", "local"),
            "processor_version": os.getenv("AWS_LAMBDA_FUNCTION_VERSION", "local")}
    s3().put_object(Bucket=bucket, Key=out_key, ContentType="application/json",
                    Body=json.dumps({"meta": meta, "records": feats}, default=str).encode())
    s3().put_object(Bucket=bucket, Key=rej_key, ContentType="application/x-ndjson",
                    Body="\n".join(json.dumps(r, default=str) for r in rejects).encode())
    log("INFO", "processed", **meta, output=out_key, rejects_key=rej_key, duration_ms=round(1000 * (time.time() - t0)))
    return {"status": "processed", "output": out_key, **meta}


def lambda_handler(event, context):
    results = []
    for rec in event.get("Records", []):
        bucket = rec["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(rec["s3"]["object"]["key"])
        version = rec["s3"]["object"].get("versionId")
        if not key.startswith("raw/") or not key.lower().endswith(".csv"):
            log("WARN", "ignored object (not raw/*.csv)", key=key); continue
        try:
            results.append(process_object(bucket, key, version))
        except Exception as e:
            log("ERROR", "processing failed", key=key, error=repr(e))
            raise  # let Lambda retry, then send to the dead-letter queue
    return {"results": results}
