"""Ingestion: download each configured public source, store it unchanged under data/raw/<source>/,
and record lineage (URL, access time, SHA-256, licence) in a manifest.

Safe to re-run: a file is only written as a new version if its content hash changed, so repeated
runs are idempotent and the manifest shows when a source actually changed.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from src.config import get_logger

log = get_logger("ingestion")


def _download(url: str, timeout: int, retries: int, backoff: int) -> bytes:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "recobee-assignment/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as err:  # network errors are retried with exponential backoff
            last_err = err
            wait = backoff * 2 ** (attempt - 1)
            log.warning("download failed (attempt %s/%s) %s: %s; retrying in %ss", attempt, retries, url, err, wait)
            time.sleep(wait)
    raise RuntimeError(f"giving up on {url}: {last_err}")


def fetch_source(name: str, spec: dict, raw_dir: Path, ingest_cfg: dict, offline: bool = False) -> dict:
    """Fetch one source. Returns the manifest entry for the version on disk."""
    src_dir = raw_dir / name
    src_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = src_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"versions": []}
    latest = manifest["versions"][-1] if manifest["versions"] else None

    if offline:
        if not latest:
            raise RuntimeError(f"offline mode but no cached copy of {name}")
        log.info("%s: offline, using cached %s", name, latest["file"])
        return latest

    data = _download(spec["url"], ingest_cfg["timeout_seconds"], ingest_cfg["retries"], ingest_cfg["backoff_seconds"])
    sha = hashlib.sha256(data).hexdigest()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if latest and latest["sha256"] == sha:
        latest["last_checked"] = now
        log.info("%s: unchanged (sha %s…), keeping %s", name, sha[:10], latest["file"])
    else:
        fname = f"{name}_{now[:10]}_{sha[:8]}{Path(spec['url']).suffix or '.csv'}"
        (src_dir / fname).write_bytes(data)
        latest = {
            "file": fname, "sha256": sha, "bytes": len(data), "url": spec["url"], "origin": spec.get("origin"),
            "license": spec.get("license"), "accessed_at": now, "last_checked": now,
        }
        manifest["versions"].append(latest)
        log.info("%s: stored new version %s (%s bytes)", name, fname, len(data))

    manifest_path.write_text(json.dumps(manifest, indent=2))
    return latest


def fetch_all(cfg: dict, offline: bool = False) -> dict[str, Path]:
    raw_dir = cfg["paths"]["raw_dir"]
    out = {}
    for name, spec in cfg["sources"].items():
        entry = fetch_source(name, spec, raw_dir, cfg["ingestion"], offline=offline)
        out[name] = raw_dir / name / entry["file"]
    return out
