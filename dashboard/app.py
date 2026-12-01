"""Recobee Movie Buzz & Performance Intelligence - Streamlit dashboard.
Run: streamlit run dashboard/app.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.config import load_config  # noqa: E402
from src.features.build import FEATURES  # noqa: E402
from src.llm.summary import build_input, get_provider, summarize  # noqa: E402
from src.llm.run_samples import benchmarks  # noqa: E402

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
st.set_page_config(page_title="Recobee Movie Buzz Intelligence", layout="wide")


@st.cache_data
def load():
    cfg = load_config()
    P = cfg["paths"]
    df = pd.read_json(P["processed_dir"] / "movie_features.json")
    sc = pd.read_csv(P["processed_dir"] / "model_scores.csv")[["movie_id", "hit_probability_oof", "top_factors"]]
    df = df.merge(sc, on="movie_id", how="left")
    wm = json.loads((P["processed_dir"] / "_watermark.json").read_text())
    rep = json.loads((P["reports_dir"] / "model_report.json").read_text())
    df["genre_label"] = df["primary_genre"].fillna("Unknown (no TMDB match)")
    df["month_label"] = df["release_month"].map(lambda m: MONTHS[int(m) - 1] if pd.notna(m) else "Unknown")
    return cfg, df, wm, rep


cfg, df, wm, rep = load()
st.title("🎬 Movie Buzz & Performance Intelligence")
st.caption(f"Data freshness: pipeline last run {wm['last_run']} UTC · {len(df)} titles (2014-15) · sources: UCI CSM dataset (YouTube trailer, social) + TMDB 5000 (metadata). "
           "Missing values are shown as '—' and excluded from averages, never treated as zero.")

# ---------------- Filters (one row) ----------------
c1, c2, c3, c4 = st.columns([2, 1, 2, 1])
genres = sorted({g for gs in df.genre for g in (gs or [])})
sel_genres = c1.multiselect("Genre (any of)", genres)
langs = sorted(df.language.dropna().unique())
sel_lang = c2.selectbox("Language", ["All"] + langs, index=(["All"] + langs).index("en") if "en" in langs else 0)
sel_months = c3.multiselect("Release month", MONTHS)
inc_unknown = c4.checkbox("Include titles without metadata", value=True, help="48 titles have no TMDB match: no genre/language/date.")

f = df.copy()
if sel_genres:
    f = f[f.genre.map(lambda gs: bool(set(gs or []) & set(sel_genres)))]
if sel_lang != "All":
    f = f[(f.language == sel_lang) | (inc_unknown & f.language.isna())]
if sel_months:
    f = f[f.month_label.isin(sel_months) | (inc_unknown & (f.month_label == "Unknown"))]
if not inc_unknown:
    f = f[f.tmdb_id.notna()]

k1, k2, k3, k4 = st.columns(4)
k1.metric("Titles in view", len(f))
k2.metric("Median buzz score", f"{f.buzz_score.median():.1f}" if len(f) else "—")
k3.metric("Median likes / 1k trailer views", f"{1000 * f.engagement_rate.median():.2f}" if len(f) else "—")
k4.metric("Hit rate (gross ≥ 2× budget)", f"{100 * f.hit.mean():.0f}%" if f.hit.notna().any() else "—")

tab1, tab2, tab3, tab4 = st.tabs(["🏆 Leaderboard", "📊 Genre & release timing", "🔎 Movie detail", "ℹ️ Model & definitions"])

with tab1:
    st.subheader("Buzz-score leaderboard: what to look at first")
    st.caption("Sorted by buzz score. 'Investigate' flags titles where buzz and the model disagree: high buzz but low hit probability (risk), or low buzz but high probability (sleeper).")
    lb = f.sort_values("buzz_score", ascending=False).copy()

    def flag(r):
        if pd.isna(r.hit_probability_oof):
            return ""
        if r.buzz_score >= 70 and r.hit_probability_oof < 0.3:
            return "⚠️ buzz high, model low"
        if r.buzz_score < 40 and r.hit_probability_oof >= 0.5:
            return "💡 possible sleeper"
        return ""
    lb["investigate"] = lb.apply(flag, axis=1)
    show = lb[["movie_name", "release_date", "genre_label", "buzz_score", "trailer_views", "engagement_rate", "star_power", "hit_probability_oof", "investigate"]].rename(columns={
        "movie_name": "Title", "release_date": "Release", "genre_label": "Primary genre", "buzz_score": "Buzz (0-100)", "trailer_views": "Trailer views",
        "engagement_rate": "Likes / view", "star_power": "Star power", "hit_probability_oof": "Hit probability"})
    st.dataframe(show, hide_index=True, use_container_width=True, height=420,
                 column_config={"Buzz (0-100)": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f"),
                                "Trailer views": st.column_config.NumberColumn(format="%d"),
                                "Likes / view": st.column_config.NumberColumn(format="%.4f"),
                                "Hit probability": st.column_config.NumberColumn(format="%.2f", help="Out-of-fold model probability (not trained on this title)")})
    top = lb.head(15)
    st.plotly_chart(px.bar(top[::-1], x="buzz_score", y="movie_name", orientation="h", color="genre_label",
                           labels={"buzz_score": "Buzz score (0-100)", "movie_name": "", "genre_label": "Primary genre"},
                           title="Top 15 trending titles by buzz score"), use_container_width=True)

with tab2:
    g = f.explode("genre").dropna(subset=["genre"])
    gs = g.groupby("genre").agg(titles=("movie_id", "size"), avg_buzz=("buzz_score", "mean"), likes_per_1k=("engagement_rate", lambda s: 1000 * s.median()), hit_rate=("hit", "mean")).reset_index()
    gs = gs[gs.titles >= 5].sort_values("avg_buzz")
    a, b = st.columns(2)
    a.plotly_chart(px.bar(gs, x="avg_buzz", y="genre", orientation="h", text="titles", labels={"avg_buzz": "Average buzz score", "genre": "", "titles": "titles"},
                          title="Average buzz by genre (≥5 titles; label = n)"), use_container_width=True)
    b.plotly_chart(px.scatter(gs, x="avg_buzz", y="hit_rate", size="titles", text="genre", labels={"avg_buzz": "Average buzz score", "hit_rate": "Hit rate"},
                              title="Buzz vs commercial hit-rate by genre").update_traces(textposition="top center").update_yaxes(tickformat=".0%"), use_container_width=True)
    m = f.dropna(subset=["release_month"]).groupby(["year", "release_month"]).agg(avg_buzz=("buzz_score", "mean"), titles=("movie_id", "size")).reset_index()
    m["month"] = m.release_month.map(lambda x: MONTHS[int(x) - 1])
    st.plotly_chart(px.line(m, x="month", y="avg_buzz", color=m.year.astype(str), markers=True, category_orders={"month": MONTHS},
                            labels={"avg_buzz": "Average buzz score", "month": "Release month", "color": "Year"}, hover_data=["titles"],
                            title="Release-period comparison: average buzz by month, 2014 vs 2015"), use_container_width=True)

with tab3:
    title = st.selectbox("Choose a title", f.sort_values("buzz_score", ascending=False).movie_name.tolist())
    if title:
        r = f[f.movie_name == title].iloc[0]
        fmt = lambda v, p="{:,.0f}": "—" if pd.isna(v) else p.format(v)
        st.markdown(f"### {r.movie_name}  \n{fmt(r.release_date, '{}')} · {', '.join(r.genre) if r.genre else 'genre unknown'} · "
                    f"language {fmt(r.language, '{}')} · director {fmt(r.director, '{}')} · cast {', '.join(r.cast) if r.cast else '—'}")
        x1, x2, x3, x4, x5 = st.columns(5)
        x1.metric("Buzz score", fmt(r.buzz_score, "{:.1f}"), help=FEATURES["buzz_score"])
        x2.metric("Trailer views", fmt(r.trailer_views))
        x3.metric("Likes / 1k views", fmt(1000 * r.engagement_rate if pd.notna(r.engagement_rate) else None, "{:.2f}"))
        x4.metric("Star power", fmt(r.star_power, "{:.2f}"), help=FEATURES["star_power"])
        x5.metric("Hit probability", fmt(r.hit_probability_oof, "{:.0%}"), help="Out-of-fold model probability that gross ≥ 2× budget")
        st.markdown(f"**Top contributing factors (logistic-regression contributions):** {r.top_factors if isinstance(r.top_factors, str) else '—'}")
        sig = pd.DataFrame({"Signal": ["Trailer likes", "Trailer dislikes", "Trailer comments", "Cast social followers", "Comments / 1k views",
                                       "Like ratio", "Holiday release", "Sequel", "Budget (USD)", "Opening screens", "IMDb rating (outcome)", "ROI (outcome)"],
                            "Value": [fmt(r.trailer_likes), fmt(r.trailer_dislikes), fmt(r.trailer_comments), fmt(r.social_followers), fmt(r.comments_per_1k_views, "{:.2f}"),
                                      fmt(r.like_ratio, "{:.1%}"), {1.0: "yes", 0.0: "no"}.get(r.is_holiday_release, "—"), {1.0: "yes", 0.0: "no"}.get(r.is_sequel, "—"),
                                      fmt(r.budget), fmt(r.screens), fmt(r.imdb_rating, "{:.1f}"), fmt(r.roi, "{:.2f}×")]})
        st.dataframe(sig, hide_index=True, use_container_width=True)
        st.markdown("#### AI buzz summary")
        res = summarize(build_input(r.to_dict(), benchmarks(df)), get_provider(cfg))
        st.info(f"**{res.output['headline']}**\n\n{res.output['summary']}")
        s1, s2 = st.columns(2)
        s1.markdown("**Signals**\n" + "\n".join(f"- {s}" for s in res.output["signals"]))
        s2.markdown("**Risks / caveats**\n" + "\n".join(f"- {s}" for s in res.output["risks"]))
        st.caption(f"Provider: {res.provider} · grounding checks passed: {res.checks_passed} · confidence: {res.output['confidence']}")

with tab4:
    best = rep["selected_model"]
    st.markdown(f"**Task:** {rep['target']} · **Prediction point:** {rep['prediction_point']} · **Selected model:** `{best}`")
    st.dataframe(pd.DataFrame({k: {**{f"holdout_2015_{m}": v for m, v in r['temporal_holdout_2015'].items()}, **{f"cv5_{m}": v for m, v in r['cv5_out_of_fold'].items()}}
                               for k, r in rep["results"].items()}).T[["holdout_2015_roc_auc", "cv5_roc_auc", "cv5_pr_auc", "cv5_f1", "cv5_balanced_accuracy"]], use_container_width=True)
    st.image(str(ROOT / "reports" / "figures" / "06_model_explainability.png"))
    st.markdown("**Feature definitions**")
    st.dataframe(pd.DataFrame(FEATURES.items(), columns=["Feature", "Definition"]), hide_index=True, use_container_width=True)
