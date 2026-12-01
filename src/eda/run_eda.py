"""EDA: answers the five questions in the brief, writes figures to reports/figures and the numbers
behind every written insight to reports/eda_stats.json (so insights can be checked)."""
from __future__ import annotations

import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from src.config import load_config
from src.features.build import buzz_score

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
plt.rcParams.update({"figure.dpi": 130, "axes.spines.top": False, "axes.spines.right": False, "font.size": 9})
C1, C2 = "#2a6f97", "#c8553d"


def spearman(x, y):
    m = x.notna() & y.notna()
    r, p = spearmanr(x[m], y[m])
    return {"rho": round(float(r), 3), "p": round(float(p), 4), "n": int(m.sum())}


def main():
    cfg = load_config()
    figdir = cfg["paths"]["reports_dir"] / "figures"
    figdir.mkdir(exist_ok=True)
    df = pd.read_json(cfg["paths"]["processed_dir"] / "movie_features.json")
    stats = {"n_movies": len(df), "n_with_metadata": int(df["tmdb_id"].notna().sum())}

    # Q1 genre
    g = df.explode("genre").dropna(subset=["genre"])
    gstat = g.groupby("genre").agg(movies=("movie_id", "size"), avg_buzz=("buzz_score", "mean"),
                                   median_engagement=("engagement_rate", "median"), hit_rate=("hit", "mean"))
    gstat = gstat[gstat.movies >= 8].sort_values("avg_buzz")
    stats["genre"] = gstat.round(4).reset_index().to_dict("records")
    fig, ax = plt.subplots(1, 2, figsize=(9, 4.2), sharey=True)
    ax[0].barh(gstat.index, gstat.avg_buzz, color=C1); ax[0].set_xlabel("Average buzz score (0-100)")
    ax[1].barh(gstat.index, 1000 * gstat.median_engagement, color=C2); ax[1].set_xlabel("Median likes per 1,000 trailer views")
    for i, n in enumerate(gstat.movies):
        ax[0].text(1, i, f"n={n}", va="center", color="white", fontsize=7)
    fig.suptitle("Q1. Buzz and trailer engagement by genre (genres with 8+ films; a film counts in each of its genres)")
    fig.tight_layout(); fig.savefig(figdir / "01_genre_buzz_engagement.png"); plt.close(fig)

    # Q2 engagement vs rating / votes
    stats["engagement_vs_rating"] = spearman(df.engagement_rate, df.imdb_rating)
    stats["views_vs_votes"] = spearman(df.trailer_views, df.num_votes)
    stats["buzz_vs_rating"] = spearman(df.buzz_score, df.imdb_rating)
    stats["buzz_vs_votes"] = spearman(df.buzz_score, df.num_votes)
    fig, ax = plt.subplots(1, 2, figsize=(9, 3.8))
    ax[0].scatter(1000 * df.engagement_rate, df.imdb_rating, s=12, alpha=.6, color=C1)
    ax[0].set_xscale("log"); ax[0].set_xlabel("Likes per 1,000 trailer views (log)"); ax[0].set_ylabel("IMDb rating")
    ax[0].set_title(f"Engagement vs rating: Spearman rho={stats['engagement_vs_rating']['rho']}")
    ax[1].scatter(df.trailer_views, df.num_votes, s=12, alpha=.6, color=C2)
    ax[1].set_xscale("log"); ax[1].set_yscale("log"); ax[1].set_xlabel("Trailer views (log)"); ax[1].set_ylabel("TMDB vote count (log)")
    ax[1].set_title(f"Trailer views vs votes: rho={stats['views_vs_votes']['rho']}")
    fig.suptitle("Q2. Is trailer engagement associated with ratings or vote counts?")
    fig.tight_layout(); fig.savefig(figdir / "02_engagement_vs_rating_votes.png"); plt.close(fig)

    # Q3 month
    m = df.dropna(subset=["release_month"]).groupby("release_month").agg(movies=("movie_id", "size"), avg_buzz=("buzz_score", "mean"), hit_rate=("hit", "mean"))
    stats["month"] = m.round(3).reset_index().to_dict("records")
    hol = df.dropna(subset=["is_holiday_release"]).groupby("is_holiday_release").agg(movies=("movie_id", "size"), avg_buzz=("buzz_score", "mean"), hit_rate=("hit", "mean"))
    stats["holiday"] = hol.round(3).reset_index().to_dict("records")
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.bar([MONTHS[int(i) - 1] for i in m.index], m.avg_buzz, color=C1)
    for i, (b, n) in enumerate(zip(m.avg_buzz, m.movies)):
        ax.text(i, b + 1, f"n={n}", ha="center", fontsize=7)
    ax.axhline(df.buzz_score.mean(), color="grey", ls="--", lw=1); ax.text(11.4, df.buzz_score.mean() + 1, "overall mean", fontsize=7, ha="right")
    ax.set_ylabel("Average buzz score"); ax.set_title("Q3. Average buzz by release month (TMDB release date)")
    fig.tight_layout(); fig.savefig(figdir / "03_buzz_by_release_month.png"); plt.close(fig)

    # Q4 star power
    stats["star_power_vs_buzz"] = spearman(df.star_power, df.buzz_score)
    stats["star_power_vs_hit"] = {"hit_mean_star_power": round(float(df[df.hit == 1].star_power.mean()), 3),
                                  "nonhit_mean_star_power": round(float(df[df.hit == 0].star_power.mean()), 3)}
    df["sp_bucket"] = pd.qcut(df.star_power, 3, labels=["Low", "Mid", "High"])
    spb = df.groupby("sp_bucket", observed=True).agg(movies=("movie_id", "size"), avg_buzz=("buzz_score", "mean"), hit_rate=("hit", "mean"))
    stats["star_power_terciles"] = spb.round(3).reset_index().astype({"sp_bucket": str}).to_dict("records")
    fig, ax = plt.subplots(1, 2, figsize=(9, 3.6))
    ax[0].scatter(df.star_power, df.buzz_score, s=12, alpha=.6, color=C1)
    ax[0].set_xlabel("star_power (mean log(1+prior films) of top-3 cast)"); ax[0].set_ylabel("Buzz score")
    ax[0].set_title(f"Spearman rho={stats['star_power_vs_buzz']['rho']} (p={stats['star_power_vs_buzz']['p']})")
    ax[1].bar(spb.index.astype(str), spb.avg_buzz, color=C2); ax[1].set_xlabel("star_power tercile"); ax[1].set_ylabel("Average buzz score")
    fig.suptitle("Q4. Is the star_power proxy associated with buzz?")
    fig.tight_layout(); fig.savefig(figdir / "04_star_power_vs_buzz.png"); plt.close(fig)

    # Q5 outliers: buzz vs commercial result
    d = df.dropna(subset=["roi", "buzz_score"]).copy()
    d["log_roi"] = np.log10(d.roi.clip(lower=1e-3))
    resid_model = np.polyfit(d.buzz_score, d.log_roi, 1)
    d["residual"] = d.log_roi - np.polyval(resid_model, d.buzz_score)
    over = d.nlargest(5, "residual"); under = d.nsmallest(5, "residual")
    cols = ["movie_name", "buzz_score", "roi", "budget", "screens", "primary_genre", "trailer_views"]
    stats["outliers_over"] = over[cols].round(2).to_dict("records")
    stats["outliers_under"] = under[cols].round(2).to_dict("records")
    stats["top_engagement"] = df.nlargest(5, "engagement_rate")[["movie_name", "engagement_rate", "trailer_views", "buzz_score"]].round(5).to_dict("records")
    stats["buzz_vs_roi"] = spearman(df.buzz_score, df.roi)
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.scatter(d.buzz_score, d.roi, s=14, alpha=.55, color="#8d99ae")
    ax.set_yscale("log"); ax.axhline(cfg["model"]["hit_roi"], color=C2, ls="--", lw=1); ax.text(1, cfg["model"]["hit_roi"] * 1.1, "hit threshold (ROI 2x)", color=C2, fontsize=7)
    for _, r in pd.concat([over, under]).iterrows():
        ax.annotate(r.movie_name, (r.buzz_score, r.roi), fontsize=6.5, xytext=(3, 3), textcoords="offset points")
    ax.set_xlabel("Buzz score"); ax.set_ylabel("ROI = gross / budget (log)")
    ax.set_title(f"Q5. Outliers: buzz vs commercial outcome (Spearman rho={stats['buzz_vs_roi']['rho']})")
    fig.tight_layout(); fig.savefig(figdir / "05_outliers_buzz_vs_roi.png"); plt.close(fig)

    # Missingness overview (for transparency)
    stats["missing_share"] = df[["release_date", "language", "cast", "director", "num_votes", "trailer_views", "trailer_likes", "social_followers", "budget", "gross"]].apply(
        lambda s: round(float(s.map(lambda v: v is None or (isinstance(v, float) and np.isnan(v)) or (isinstance(v, list) and not v)).mean()), 3)).to_dict()
    (cfg["paths"]["reports_dir"] / "eda_stats.json").write_text(json.dumps(stats, indent=1, default=str))
    print(json.dumps(stats, indent=1, default=str)[:6000])
    sens = buzz_sensitivity(df, cfg["features"]["buzz_weights"])
    (cfg["paths"]["reports_dir"] / "buzz_sensitivity.json").write_text(json.dumps(sens, indent=1))
    print("buzz sensitivity:", {k: sens[k] for k in ["min_spearman", "min_top10_overlap"]})


def buzz_sensitivity(df: pd.DataFrame, weights: dict, delta: float = 0.05) -> dict:
    """Robustness check for the buzz-score design: move each weight by +-delta (buzz_score re-normalises
    the weights) and compare the resulting ranking of all titles with the original one."""
    base = buzz_score(df, weights)
    runs = []
    for k in weights:
        for d in (-delta, delta):
            s = buzz_score(df, dict(weights, **{k: weights[k] + d}))
            runs.append({"weight": k, "delta": d, "spearman_vs_base": round(float(spearmanr(base, s, nan_policy="omit")[0]), 4),
                         "top10_overlap": len(set(base.nlargest(10).index) & set(s.nlargest(10).index))})
    return {"method": f"each buzz weight moved by +-{delta}, Spearman rank correlation with the base ranking over all titles",
            "base_weights": weights, "n_titles": int(base.notna().sum()),
            "min_spearman": min(r["spearman_vs_base"] for r in runs),
            "min_top10_overlap": min(r["top10_overlap"] for r in runs), "runs": runs}


if __name__ == "__main__":
    main()
