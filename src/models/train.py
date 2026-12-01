"""Classical ML: will a title be a commercial hit (gross >= 2x budget)?

Why this target: it is a true business outcome (not a proxy built from the same signals as buzz_score),
so the model tells marketing/production whether early buzz signals carry information about performance.

Prediction point (T0): theatrical release date. Inputs are restricted to what is known at T0:
trailer engagement, cast social followers, budget, opening screens, sequel flag, release timing, genre
and cast history (star_power uses only films released before T0). Outcome-side columns (gross, roi,
ratings, votes, popularity, sentiment) are blocked by `leakage_blocklist` and asserted absent.

Evaluation
- Temporal hold-out: train on 2014 releases, test on 2015 releases (mimics scoring future titles).
- 5-fold stratified CV on all titles for a more stable estimate (small n).
- Baselines: majority class, and logistic regression on buzz_score alone.
"""
from __future__ import annotations

import json

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, balanced_accuracy_score, brier_score_loss, f1_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src.config import load_config

NUMERIC = ["log_views", "log_likes", "log_comments", "engagement_rate", "like_ratio", "comments_per_1k_views",
           "log_followers", "log_budget", "log_screens", "is_sequel", "is_holiday_release", "star_power",
           "star_prior_rating", "release_month_sin", "release_month_cos", "has_metadata"]
CATEGORICAL = ["primary_genre"]
BASELINE_FEATURE = ["buzz_score"]


def make_xy(df: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, pd.Series]:
    d = df[df["hit"].notna()].copy()
    d["log_views"] = np.log1p(d.trailer_views)
    d["log_likes"] = np.log1p(d.trailer_likes)
    d["log_comments"] = np.log1p(d.trailer_comments)
    d["log_followers"] = np.log1p(d.social_followers)
    d["log_screens"] = np.log1p(d.screens)
    d["release_month_sin"] = np.sin(2 * np.pi * d.release_month / 12)
    d["release_month_cos"] = np.cos(2 * np.pi * d.release_month / 12)
    d["has_metadata"] = d.tmdb_id.notna().astype(float)
    top = d.primary_genre.value_counts()
    d["primary_genre"] = d.primary_genre.where(d.primary_genre.isin(top[top >= 8].index), "Other/unknown").fillna("Other/unknown")
    X = d[NUMERIC + CATEGORICAL + BASELINE_FEATURE + ["year", "movie_id", "movie_name"]]
    blocked = set(cfg["model"]["leakage_blocklist"]) & set(NUMERIC + CATEGORICAL)
    assert not blocked, f"leakage: {blocked} used as inputs"
    return X, d["hit"].astype(int)


def preprocessor(numeric, categorical):
    return ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)), ("scale", StandardScaler())]), numeric),
        ("cat", OneHotEncoder(handle_unknown="ignore"), categorical),
    ])


def models(seed: int) -> dict:
    return {
        "majority_baseline": Pipeline([("pre", preprocessor(BASELINE_FEATURE, [])), ("clf", DummyClassifier(strategy="prior"))]),
        "buzz_score_only_logreg": Pipeline([("pre", preprocessor(BASELINE_FEATURE, [])), ("clf", LogisticRegression(class_weight="balanced"))]),
        "logistic_regression": Pipeline([("pre", preprocessor(NUMERIC, CATEGORICAL)), ("clf", LogisticRegression(C=0.3, class_weight="balanced", max_iter=2000))]),
        "random_forest": Pipeline([("pre", preprocessor(NUMERIC, CATEGORICAL)), ("clf", RandomForestClassifier(
            n_estimators=400, min_samples_leaf=5, max_features="sqrt", class_weight="balanced_subsample", random_state=seed))]),
    }


def scores(y, p, thr=0.5) -> dict:
    pred = (p >= thr).astype(int)
    out = {"roc_auc": roc_auc_score(y, p) if len(set(y)) > 1 else None, "pr_auc": average_precision_score(y, p),
           "f1": f1_score(y, pred, zero_division=0), "balanced_accuracy": balanced_accuracy_score(y, pred), "brier": brier_score_loss(y, p)}
    return {k: (round(float(v), 3) if v is not None else None) for k, v in out.items()}


def write_model_card(cfg: dict, report: dict, final) -> dict:
    """Model versioning: models/model_card.json ties the saved artifact (by SHA-256) to the exact raw data
    versions (manifest hashes), the code version (git SHA when run in a checkout), parameters and metrics.
    In AWS the same card is stored next to the artifact under s3://<bucket>/models/<run-id>/."""
    import platform
    import subprocess
    from datetime import datetime, timezone
    from hashlib import sha256

    import sklearn

    P = cfg["paths"]
    try:
        git_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=P["models_dir"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        git_sha = None  # not a git checkout (e.g. unzipped submission)
    data = {m.parent.name: {k: json.loads(m.read_text())["versions"][-1][k] for k in ("file", "sha256")}
            for m in sorted(P["raw_dir"].glob("*/manifest.json"))}
    params = {k: v for k, v in final.named_steps["clf"].get_params().items() if isinstance(v, (int, float, str, bool, type(None)))}
    best = report["selected_model"]
    card = {"model": "hit_classifier", "artifact": "models/hit_model.joblib",
            "artifact_sha256": sha256((P["models_dir"] / "hit_model.joblib").read_bytes()).hexdigest(),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_sha": git_sha,
            "data_versions": data, "target": report["target"], "prediction_point": report["prediction_point"],
            "algorithm": best, "params": params, "inputs": report["inputs"], "trained_on_rows": report["n"],
            "metrics": report["results"][best],
            "environment": {"python": platform.python_version(), "scikit-learn": sklearn.__version__, "pandas": pd.__version__, "numpy": np.__version__},
            "limitations": "231 titles (2014-15), domestic gross, trailer snapshot timing unknown; see README section 6."}
    (P["models_dir"] / "model_card.json").write_text(json.dumps(card, indent=1))
    return card


def main():
    cfg = load_config()
    seed = cfg["model"]["random_state"]
    df = pd.read_json(cfg["paths"]["processed_dir"] / "movie_features.json")
    X, y = make_xy(df, cfg)
    feats = NUMERIC + CATEGORICAL + BASELINE_FEATURE
    train, test = X.year == 2014, X.year == 2015
    report = {"target": f"hit = gross >= {cfg['model']['hit_roi']} x budget", "prediction_point": cfg["model"]["prediction_point"],
              "n": int(len(y)), "class_balance": {"hit": int(y.sum()), "not_hit": int((1 - y).sum())},
              "temporal_split": {"train_2014": int(train.sum()), "test_2015": int(test.sum())}, "inputs": NUMERIC + CATEGORICAL,
              "excluded_for_leakage": cfg["model"]["leakage_blocklist"], "results": {}}

    cv = StratifiedKFold(cfg["model"]["cv_folds"], shuffle=True, random_state=seed)
    oof = {}
    for name, m in models(seed).items():
        m.fit(X[train][feats], y[train])
        p_test = m.predict_proba(X[test][feats])[:, 1]
        p_oof = cross_val_predict(models(seed)[name], X[feats], y, cv=cv, method="predict_proba")[:, 1]
        oof[name] = p_oof
        report["results"][name] = {"temporal_holdout_2015": scores(y[test], p_test), "cv5_out_of_fold": scores(y, p_oof)}

    best = max(["logistic_regression", "random_forest"], key=lambda n: report["results"][n]["cv5_out_of_fold"]["roc_auc"])
    report["selected_model"] = best

    # Final model on all data (for scoring new titles); dashboard shows out-of-fold scores to avoid in-sample optimism.
    final = models(seed)[best].fit(X[feats], y)
    cfg["paths"]["models_dir"].mkdir(exist_ok=True)
    joblib.dump({"model": final, "features": feats, "trained_on": int(len(y))}, cfg["paths"]["models_dir"] / "hit_model.joblib")
    write_model_card(cfg, report, final)

    # Explainability 1: permutation importance on the 2015 hold-out (model fitted on 2014)
    m_t = models(seed)[best].fit(X[train][feats], y[train])
    pi = permutation_importance(m_t, X[test][feats], y[test], scoring="roc_auc", n_repeats=30, random_state=seed)
    imp = pd.DataFrame({"feature": feats, "importance": pi.importances_mean, "std": pi.importances_std}).sort_values("importance", ascending=False)
    report["permutation_importance_holdout"] = imp.round(4).to_dict("records")

    # Explainability 2: logistic-regression coefficients (standardised), used for per-title explanations
    lr = models(seed)["logistic_regression"].fit(X[feats], y)
    names = lr.named_steps["pre"].get_feature_names_out()
    coefs = pd.Series(lr.named_steps["clf"].coef_[0], index=names).sort_values()
    report["logreg_coefficients"] = {k.replace("num__", "").replace("cat__", ""): round(float(v), 3) for k, v in coefs.items()}
    contrib = lr.named_steps["pre"].transform(X[feats])
    contrib = pd.DataFrame(contrib.toarray() if hasattr(contrib, "toarray") else contrib, columns=names) * lr.named_steps["clf"].coef_[0]
    top_factors = [", ".join(f"{c.replace('num__', '').replace('cat__', '')} ({'raises' if v > 0 else 'lowers'} odds)"
                             for c, v in row.abs().sort_values(ascending=False).head(3).items() for v in [row[c]]) for _, row in contrib.iterrows()]

    out = pd.DataFrame({"movie_id": X.movie_id, "movie_name": X.movie_name, "hit_probability_oof": oof[best].round(3),
                        "hit_actual": y, "top_factors": top_factors})
    out.to_csv(cfg["paths"]["processed_dir"] / "model_scores.csv", index=False)

    rep_dir = cfg["paths"]["reports_dir"]
    (rep_dir / "model_report.json").write_text(json.dumps(report, indent=1))
    fig, ax = plt.subplots(1, 2, figsize=(10, 4.2))
    top = imp.head(10)[::-1]
    ax[0].barh(top.feature, top.importance, xerr=top["std"], color="#2a6f97"); ax[0].set_xlabel("Drop in ROC-AUC when shuffled (2015 hold-out)")
    ax[0].set_title(f"Permutation importance ({best})")
    c = coefs[coefs.abs().sort_values().index][-12:]
    ax[1].barh([k.replace("num__", "").replace("cat__", "") for k in c.index], c.values, color=["#c8553d" if v < 0 else "#2a6f97" for v in c.values])
    ax[1].set_title("Logistic regression coefficients (standardised)"); ax[1].axvline(0, color="grey", lw=0.8)
    fig.tight_layout(); fig.savefig(rep_dir / "figures" / "06_model_explainability.png", dpi=130); plt.close(fig)
    print(json.dumps({k: report[k] for k in ["n", "class_balance", "temporal_split", "selected_model", "results"]}, indent=1))
    print(imp.head(8).to_string())


if __name__ == "__main__":
    main()
