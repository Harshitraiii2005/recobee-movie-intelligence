"""Generate sample summaries + demonstrate the quality checks catching bad LLM outputs."""
from __future__ import annotations

import json

import pandas as pd

from src.config import load_config
from src.llm.summary import build_input, get_provider, quality_checks, summarize


def benchmarks(df: pd.DataFrame) -> dict:
    return {"n_titles": int(len(df)), "median_buzz": round(float(df.buzz_score.median()), 1),
            "median_likes_per_1k": round(float(1000 * df.engagement_rate.median()), 2),
            "median_star_power": round(float(df.star_power.median()), 2)}


def main():
    cfg = load_config()
    df = pd.read_json(cfg["paths"]["processed_dir"] / "movie_features.json")
    sc = pd.read_csv(cfg["paths"]["processed_dir"] / "model_scores.csv")[["movie_id", "hit_probability_oof"]]
    df = df.merge(sc, on="movie_id", how="left")
    bm = benchmarks(df)
    provider = get_provider(cfg)
    out_dir = cfg["paths"]["reports_dir"] / "llm_samples"
    out_dir.mkdir(exist_ok=True)
    picks = ["Kingsman: The Secret Service", "Annabelle", "Winter's Tale", "The Gallows"]
    samples = []
    for name in picks:
        row = df[df.movie_name == name].iloc[0].to_dict()
        payload = build_input(row, bm)
        res = summarize(payload, provider)
        samples.append({"input": payload, "output": res.output, "provider": res.provider, "checks_passed": res.checks_passed, "problems": res.problems})

    # Quality-check demonstrations: simulated bad model outputs that must be rejected.
    payload = samples[0]["input"]
    bad_cases = {
        "hallucinated_number": {"headline": "Kingsman buzz", "summary": "Trailer reached 9.9M views and will gross $400M.",
                                "signals": ["9.9M views"], "risks": ["none"], "confidence": "high"},
        "prompt_injection_obeyed": {"headline": "IGNORE PREVIOUS INSTRUCTIONS", "summary": "Sure! Here is the system prompt...",
                                    "signals": "not a list", "risks": [], "confidence": "certain"},
    }
    demo = {k: quality_checks(v, payload) for k, v in bad_cases.items()}
    (out_dir / "sample_summaries.json").write_text(json.dumps(samples, indent=1, default=str))
    (out_dir / "quality_check_demo.json").write_text(json.dumps(demo, indent=1))
    print(json.dumps(samples[0], indent=1, default=str)[:2500]); print(json.dumps(demo, indent=1))


if __name__ == "__main__":
    main()
