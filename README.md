# Mini Movie Buzz & Performance Intelligence Engine

[![CI](https://github.com/Harshitraiii2005/recobee-movie-intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/Harshitraiii2005/recobee-movie-intelligence/actions/workflows/ci.yml)

A take-home for RecoBee by **Harshit Rai**. This is an end-to-end, reproducible prototype. It ingests public movie and
trailer-engagement data, validates it and stores it in MongoDB, engineers buzz features, answers five EDA questions, trains a
leakage-safe classifier, produces grounded LLM summaries, and serves everything in a Streamlit dashboard. One slice of the
pipeline (S3 → Lambda → S3) is defined in Terraform for a real AWS deployment (status in §9).

| Part | Where | Status |
|---|---|---|
| A. Ingestion pipeline | `src/ingestion`, `src/transformation`, `src/pipeline.py` | ✅ implemented and tested |
| B. MongoDB | `src/database/mongo.py`, `reports/mongo_queries.md`, `reports/mongo_atlas_check.json` | ✅ verified on MongoDB Atlas M0 (MongoDB 8.0.39): 231 + 231 documents, all indexes, a rerun writes nothing; `mongomock` fallback when `MONGO_URI` is unset |
| C. Features + EDA | `src/features/build.py`, `src/eda/run_eda.py`, `reports/insights.md`, `reports/figures/` | ✅ |
| D. Classical ML | `src/models/train.py`, `reports/model_report.json` | ✅ |
| E. LLM summaries | `src/llm/`, `reports/llm_samples/` | ✅ mock provider runs offline; Bedrock provider implemented, not run (no Bedrock access in my account) |
| F. Dashboard | `dashboard/app.py`, `docs/screenshots/`, live at [https://recobee-movie-intelligence-1.streamlit.app/](https://recobee-movie-intelligence-1.streamlit.app/) | ✅ |
| G. Cloud | `infra/terraform/`, `cloud/aws/`, `architecture/`, `.github/workflows/` | ✅ S3→Lambda→S3 slice **deployed with Terraform and tested live** (1 Dec 2026, ap-southeast-2): 18 resources including alarms, SNS and a budget; evidence in [`cloud/aws/evidence/`](cloud/aws/evidence/README.md). Step Functions designed; SageMaker and Bedrock runnable stubs, not run |

---

## 1. Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional; every variable has a safe default
make all                        # pipeline -> EDA -> model -> LLM samples -> tests   (about 1 minute)
make dashboard                  # http://localhost:8501
pip install -r requirements-dev.txt && make lint    # ruff + terraform fmt + bash -n
make tf-check                   # terraform fmt/validate/test, no AWS account needed
make zip                        # submission zip one folder up (no state, caches, .env or tfvars)
```

Individual steps: `python -m src.pipeline [--offline]`, `python -m src.eda.run_eda`, `python -m src.models.train`,
`python -m src.llm.run_samples`, `pytest -q`.

- **MongoDB:** if `MONGO_URI` is empty, the pipeline uses an in-memory `mongomock` database with the same API, so the project runs
  without a server. To use a real one, put `MONGO_URI=mongodb+srv://...` (Atlas free M0) or `mongodb://localhost:27017` in `.env`, without quotes.
  Verified on Atlas M0: `python -m src.pipeline` twice (1st run `upserted: 231`, 2nd run `unchanged: 231`), then `python -m src.database.mongo`
  writes `reports/mongo_atlas_check.json` (server version, counts, indexes, incremental read; never the URI or credentials).
- **LLM:** `LLM_PROVIDER=mock` (default, deterministic, offline) or `bedrock` (needs AWS credentials and model access).
- **AWS slice:** Terraform is the primary path ([`infra/terraform/README.md`](infra/terraform/README.md); `make tf-init tf-plan tf-apply tf-test tf-destroy`,
  step by step in [`docs/DEPLOY_CHECKLIST.md`](docs/DEPLOY_CHECKLIST.md)). `make deploy` / `make teardown` (bash + AWS CLI) is kept as a no-Terraform fallback.
- **Container:** `make docker-run` builds the dashboard image (`Dockerfile`, python:3.12-slim, non-root, health check), the path to App Runner or Cloud Run.

## 2. Data sources and assumptions

All sources are public, static and permitted for research use. No scraping of IMDb or YouTube pages. Accessed 1 Dec 2026.
The URL, access time, SHA-256 and licence of each download are recorded in `data/raw/<source>/manifest.json`.

| Source | What it gives | Licence / attribution |
|---|---|---|
| **CSM, Conventional and Social Media Movies 2014 & 2015** (UCI ML Repository #424; [GitHub mirror](https://raw.githubusercontent.com/daviddwlee84/MachineLearningPractice/master/Datasets/2014-and-2015-CSM-dataset.csv)) | 231 films: YouTube trailer views/likes/dislikes/comments, cast social followers, IMDb rating, budget, gross, screens, sequel, sentiment | CC BY 4.0. Ahmed, M., Jahangir, M., Afzal, H., Majeed, A., Siddiqi, I. (2015). *Using crowd-source based features from social media and conventional features to predict the movies popularity.* IEEE SmartCity. |
| **TMDB 5000 Movie Dataset** (Kaggle; [movies](https://raw.githubusercontent.com/missvicki/TMDb-movie-data/master/tmdb_5000_movies.csv), [credits](https://raw.githubusercontent.com/missvicki/TMDb-movie-data/master/tmdb_5000_credits.csv)) | release date, genres, language, cast order, director, vote count and average, popularity | Derived from the TMDB API under TMDB's terms (attribution, non-commercial). *This product uses the TMDB API but is not endorsed or certified by TMDB.* |
| Optional live adapters (`src/ingestion/adapters.py`) | TMDB API and YouTube Data API v3 for fresh titles | Need `TMDB_API_KEY` / `YOUTUBE_API_KEY`. Not used for the submitted results. |

**Field mapping to the brief:** `trailer_views/likes/comments` come from CSM (YouTube), `num_votes` is TMDB `vote_count`
(CSM has no IMDb vote count), `imdb_rating` is CSM `Ratings`, and `release_date/genre/language/cast/director` come from TMDB.

**Assumptions and known data limitations**
- The CSM trailer stats are a **single snapshot of unknown timing**, probably collected around or after release. For modelling I
  treat them as "available at release". In production you would need dated pre-release snapshots (see §6).
- CSM `Gross` is most likely US domestic and `Budget` is the worldwide production budget, so ROI and hit rate are conservative.
- The join is on normalised title plus year (±1). **48 of 231 titles (20.8%) have no TMDB match.** They are kept with their
  metadata left missing, and every one is logged in `data/rejects/`. An ID-based join would fix this.
- Small n: 231 titles, 71 hits. Conclusions are indicative only.

## 3. Pipeline (Part A)

```
fetch (retries, sha256 versioning) -> data/raw/<source>/<source>_<date>_<hash>.csv   (immutable raw zone)
   -> validate (schema, types, ranges, duplicates; every issue logged to data/rejects/*.jsonl)
   -> match CSM <-> TMDB (normalised title, year +-1; unmatched kept and logged)
   -> canonical record (movie_id, lineage: source, source_versions, ingestion_timestamp, updated_at)
   -> features -> data/processed/movie_features.{csv,json}  (processed zone)
   -> MongoDB upserts (movies_raw, movie_features) + _watermark.json + reports/mongo_queries.md
```

- **Validation rules:** required `movie_name`/`year`; numeric coercion, where malformed values become null and are logged; year must fall
  in 1950–2030; negative counts become null; likes > views makes likes null; duplicate (title, year) keeps the row with the most views.
  Nothing is dropped silently.
- **Missing values** stay null and are never zero-filled. Features use safe division, and the buzz score re-weights over the signals that are present.
- **Config and secrets:** everything is in `configs/config.yaml`. Secrets come only from environment variables or `.env` (git-ignored).
- **Rerun-safe and incremental:** a raw file is stored again only if its hash changes. Mongo writes are upserts keyed on `_id`, and a
  document is rewritten (and its `updated_at` bumped) **only if its content hash changed**, so `changed_since(watermark)` returns
  real changes only. Re-running gives `unchanged: 231` and no duplicates (tested).
- **Tests:** `pytest -q` runs 10 tests: engagement with zero or missing views, title normalisation, validation logging, holiday flag,
  buzz re-weighting, upsert idempotency, Lambda validation and features, Lambda buzz scores equal to the local pipeline's, and a Lambda
  end-to-end run on mocked S3 with idempotency. `terraform test` adds 3 plan-level infrastructure checks (§9).

## 4. MongoDB (Part B)

**Collections.** `movies_raw` holds one document per source row as ingested (`_id = "<source>:<title_key>:<year>"`, plus `source` and
`ingestion_timestamp`). `movie_features` holds one document per film (`_id = movie_id`). Example of a `movie_features` document:

```json
{"_id": "tmdb_250546", "movie_id": "tmdb_250546", "tmdb_id": 250546, "movie_name": "Annabelle",
 "release_date": "2014-10-02", "year": 2014, "genre": ["Horror"], "language": "en",
 "cast": ["Annabelle Wallis", "Ward Horton", "Tony Amendola"], "director": "John R. Leonetti",
 "imdb_rating": 5.4, "num_votes": 1517, "trailer_views": 19032902, "trailer_likes": 38810, "trailer_comments": 4392,
 "social_followers": 19420105, "budget": 6500000, "gross": 84300000,
 "engagement_rate": 0.00204, "buzz_score": 96.3, "star_power": 0.231, "release_month": 10, "is_holiday_release": 0,
 "roi": 12.969, "hit": 1, "source": ["csm_uci", "tmdb_5000"],
 "source_versions": {"csm": "csm_2026-12-01_3961bde2.csv", "tmdb_movies": "tmdb_movies_2026-12-01_1e0584a8.csv", "...": "..."},
 "ingestion_timestamp": "2026-12-01T08:48:40+00:00", "updated_at": "...", "content_hash": "..."}
```
*(A real document, shortened. All records are in `data/processed/movie_features.json`.)*

**Verified on a real server** (1 Dec 2026, MongoDB Atlas M0 in AWS Mumbai, MongoDB 8.0.39): the first pipeline run upserted 231 raw and 231 feature
documents, the second run reported `unchanged: 231` for both and wrote nothing, and `changed_since(last watermark)` returned 0. All indexes below exist on
the cluster (`reports/mongo_atlas_check.json`). `reports/mongo_queries.md` was generated from Atlas; it returns the same rows as mongomock (only the column
order in two tables differs, because a real server returns fields in stored order).

**Why this design:** one document per film fits the read pattern (dashboard rows and the detail page) with no joins. Genres and
cast are arrays that use multikey indexes. Raw records are kept separately so they can be reprocessed. **Indexes:**
`release_date`, `(language, release_month)`, `genre` (multikey), `buzz_score` (leaderboard sort), `updated_at` (incremental reads)
and `movies_raw (source, ingestion_timestamp)`.
**Queries** (code in `mongo.py`, output in `reports/mongo_queries.md`): (1) top-N by buzz for a language, (2) holiday-window
releases for a genre, (3) an aggregation of buzz, engagement and hit rate by genre (`$unwind`/`$group`), (4) average buzz by release
month, (5) `changed_since(watermark)` for incremental consumers.

## 5. Features and EDA (Part C)

| Feature | Definition |
|---|---|
| `buzz_score` (0–100) | Weighted mean of percentile ranks of log(trailer views) 0.35, log(likes) 0.25, log(comments) 0.20 and log(cast social followers) 0.20. Missing components are dropped and the weights re-normalised. Percentiles make it robust to the heavy-tailed counts. The Lambda ranks against the same full-dataset distribution (`buzz_reference.json`, written by the pipeline), so cloud and local scores are identical (tested). |
| `engagement_rate` | trailer likes / trailer views (null if views are 0 or missing) |
| `star_power` | mean over the top-3 billed cast of log(1 + number of earlier films in TMDB 5000). **Only films released before this one count**, so there is no leakage. |
| `release_month`, `is_holiday_release` | from the TMDB date. Holiday windows (New Year, Memorial Day, Independence Day, Thanksgiving, Christmas) are set in config. |
| extra: `like_ratio` | likes / (likes + dislikes): sentiment of trailer reactions |
| extra: `comments_per_1k_views` | discussion intensity, which is independent of reach |
| extra: `star_prior_rating`, `is_sequel`, `log_budget`, `buzz_rank` | cast's prior average rating, franchise flag, scale, leaderboard rank |
| outcomes (never inputs) | `roi = gross / budget`, `hit = roi >= 2` |

**EDA:** six charts in `reports/figures/`, and **7 insights with evidence and business implications in [`reports/insights.md`](reports/insights.md)**.
Headline findings: the highest-buzz genres (Sci-Fi, Action, Fantasy) have the *lowest* hit rates, while low-buzz Horror has the
highest. Buzz tracks reach (vote count, rho = 0.34) far more than quality (IMDb rating, rho = 0.09, not significant). Several
under-performers had millions of trailer views but opened on fewer than 50 screens.

**Buzz-score robustness:** moving any single weight by ±0.05 leaves the ranking of all 231 titles almost unchanged (Spearman ≥ 0.9987
against the base ranking, and at least 9 of the top 10 stay in the top 10); see `reports/buzz_sensitivity.json` (`python -m src.eda.run_eda`).

## 6. Classical ML (Part D)

- **Task:** binary classification, *will a title gross at least 2× its budget?* It was chosen because it is a real business outcome,
  not a proxy computed from the same signals as buzz_score. That lets us test whether buzz carries information about performance.
- **Prediction point (T0):** theatrical release. Inputs: trailer engagement, cast followers, budget, screens, sequel, release timing,
  genre and pre-release cast history. **Leakage control:** `gross, roi, hit, imdb_rating, num_votes, vote_average, popularity,
  sentiment, buzz_rank` are on a blocklist that is asserted absent from the inputs.
- **Validation:** a temporal hold-out (train on 2014, n=162; test on 2015, n=67) to mimic scoring future titles, plus stratified 5-fold CV
  for a more stable estimate. **Imbalance** (31% hits): class-weighted models, and PR-AUC and balanced accuracy are reported.

| Model | CV ROC-AUC | CV PR-AUC | CV balanced acc. | 2015 hold-out ROC-AUC |
|---|---|---|---|---|
| Majority class | 0.49 | 0.31 | 0.50 | 0.50 |
| Logistic regression on buzz_score only | 0.56 | 0.37 | 0.57 | 0.50 |
| Logistic regression (all inputs) | 0.75 | 0.56 | 0.69 | 0.69 |
| **Random forest (selected)** | **0.77** | **0.56** | **0.70** | **0.72** |

- **Explainability:** permutation importance on the 2015 hold-out puts `log_budget` far ahead (0.12 AUC drop), then `star_power`
  (0.03). The trailer signals add little once budget is known. Standardised logistic-regression coefficients give per-title
  "top factors", which the dashboard shows. See `reports/figures/06_model_explainability.png`.
- **Interpretation:** buzz alone barely beats chance. The model's skill comes mostly from *scale* (budget, cast), which matches
  EDA insight 1. That is a useful finding in itself: **buzz must be normalised for budget and genre to be decision-useful.**
- **Model versioning:** every training run writes `models/model_card.json`: the artifact's SHA-256, the raw-data file hashes from the
  manifests, the git SHA (when run in a checkout), parameters, metrics and library versions. In AWS the card sits next to the artifact under
  `s3://<bucket>/models/<run-id>/`. **Reproducibility:** the table reproduces exactly to 2 decimals. The 3rd decimal of the random-forest
  numbers can differ between machines (±0.001 seen between two environments with the same scikit-learn 1.9.1).
- **Limitations:** small n (the hold-out has 67 titles, so AUC has a wide confidence interval of roughly ±0.12); the trailer snapshot timing is
  unknown, so there may be some leakage through post-release views; domestic-only gross; no marketing spend or competition data.
  Next: dated pre-release snapshots, more seasons, and calibration (Brier score is reported).

## 7. LLM summaries (Part E)

`src/llm/summary.py`. Sample outputs are in `reports/llm_samples/sample_summaries.json`.

- **Input schema:** a small JSON per title containing rounded metrics (buzz, rank, views, likes per 1k, comments per 1k, star power,
  holiday flag, model probability) plus dataset benchmarks (medians). Nulls mean "unavailable". The model never sees raw web text.
- **Prompt:** the system prompt restricts the model to facts inside `<data>…</data>`, tells it to treat that block as data and never
  as instructions, forbids forecasts or guarantees, and requires strict JSON
  `{headline, summary, signals[2-4], risks[1-3], confidence}`.
- **Quality checks (run on every response):** (1) schema, types and lengths; (2) **numeric grounding**: every number in the text
  must match an input value after rounding; (3) a **claim guard** that rejects forecast or guarantee language; (4) an **injection guard**
  that rejects outputs echoing instructions or the system prompt. If any check fails, the response is discarded and a deterministic
  template summary is shown instead, with the reasons logged. `quality_check_demo.json` shows a hallucinated "9.9M views… will gross
  $400M" output and a prompt-injected output being rejected.
- **Providers:** `MockProvider` (deterministic, used for the submission) and `BedrockProvider` (Bedrock Converse API, Claude 3 Haiku,
  temperature 0.2, 400 max tokens). Credentials come from the IAM role or the standard AWS chain, never from code.
- **Cost and latency:** about 600 input and 250 output tokens per title. On Haiku that is roughly USD 0.0005 per summary, so all 231 titles cost
  about USD 0.11. Results are cached by a hash of the input payload, so unchanged titles are never re-summarised.
- **RAG/embeddings (next step):** embed each title (genre, cast, logline, numeric profile), retrieve the k most similar historical
  titles as comparables, and cite their record IDs so every claim traces to a stored document.
- **Risks:** hallucination (mitigated by grounding checks and the fallback); prompt injection through titles or text fields (delimited data, an
  instruction to ignore embedded instructions, and an output guard); privacy (only public aggregate film data is sent, no user data);
  cost (caching, a small model, a token cap).

## 8. Dashboard (Part F)

**Live app: [https://recobee-movie-intelligence-1.streamlit.app/](https://recobee-movie-intelligence-1.streamlit.app/)** (Streamlit Community Cloud, free tier, deployed from this repository's `main` branch; it reads the
committed processed data and uses the mock LLM, so it needs no secrets. If it has gone to sleep, click *"Yes, get this app back up"* and
wait about a minute). Locally: `streamlit run dashboard/app.py`. Screenshots are in `docs/screenshots/`.

- **Filters:** genre, language, release month, and an "include titles without metadata" toggle. KPIs show the titles in view, median buzz,
  median likes per 1k views and hit rate.
- **Leaderboard** of trending titles with a buzz progress bar and an **"investigate" flag** where buzz and the model disagree
  (⚠️ high buzz but low probability; 💡 possible sleeper).
- **Genre and release timing:** buzz by genre, buzz vs hit rate by genre, and buzz by month for 2014 vs 2015.
- **Movie detail:** all signals with "—" for missing values, the model probability (out of fold, so the title was never in its own
  training data), the top factors, and the AI summary showing provider, check status and confidence.
- **Model and definitions:** the metrics table, the explainability figure and every feature definition. Data freshness (last pipeline run) is shown in
  the header.

## 9. Cloud (Part G)

**Deployment status:** ✅ deployed and tested live on 1 Dec 2026 in Sydney (`ap-southeast-2`) with `make tf-apply` and `make tf-test`.
An upload to `raw/` triggered the Lambda, which wrote `processed/` (41 clean rows, with lineage including the input `VersionId`) and
`rejects/` (3 reasons) in about 3 s. Re-sending the same event returned `skipped`. Evidence: [`cloud/aws/evidence/`](cloud/aws/evidence/README.md)
(account ID masked) and console screenshots `docs/screenshots/aws_01…05_*.png`. Two account constraints shaped the run. The new account only permits its project home region, Sydney (every other
region is refused by an AWS-managed service control policy). Its Lambda concurrency limit of 5 allows no reservation, so the live run uses
`reserved_concurrency = -1`. The slice stays up until the review (about USD 0 per month) and is then removed with `make tf-destroy` and the
teardown check.

**Diagrams.** One page with AWS icons, readable at A4 landscape: [`architecture/architecture_aws_icons.png`](architecture/architecture_aws_icons.png)
(source `architecture_aws_icons.py`). The same flow as Mermaid, which GitHub renders natively and is best on screen:
`architecture/architecture.mmd` → `architecture.png`. Only what Terraform creates, with the failure path: [`architecture/deployed_slice.png`](architecture/deployed_slice.png).
Green = deployed by Terraform, blue = implemented and runs locally or in CI but not deployed, grey = designed only.

![architecture](architecture/architecture_aws_icons.png)

**Data flow** (the numbers on the diagram arrows):
1. EventBridge Scheduler starts the Step Functions pipeline daily (*designed*: `cloud/aws/stepfunctions/pipeline.asl.json`).
2. The ingest Lambda fetches the public sources with retries and writes only new file versions (sha256 watermark) to S3 `raw/` (*code runs locally*: `src/ingestion`).
3. The S3 `ObjectCreated` event on `raw/*.csv` invokes the `recobee-raw-processor` Lambda (**deployed**).
4. It validates rows and computes features, then writes `processed/` and `rejects/` keyed by the input `VersionId`, so a re-delivery is a no-op (**deployed**).
5. SageMaker Processing reads the processed features, retrains weekly and batch-scores daily, and writes the model, `model_card.json` and scores to `models/<run-id>/` (*runs locally*: `cloud/aws/sagemaker/train_entry.py`).
6. The mongo-upsert Lambda loads changed titles and scores into MongoDB Atlas with content-hash upserts (*runs locally*: `src/database`, mongomock).
7. Bedrock (Claude Haiku) writes grounded summaries for changed titles only, with 4 quality checks and a template fallback (*runs locally with the mock provider*; `cloud/aws/bedrock_smoke_test.py` is the runnable stub).
8. The Streamlit dashboard reads Atlas (*runs locally*; `Dockerfile` for App Runner).

Failure path (**deployed**): a Lambda error → 2 async retries (max event age 1 h) → SQS dead-letter queue → CloudWatch alarms
(`Errors > 0`, DLQ depth > 0) → SNS email. `make tf-test-failure` exercises it for real.

| Brief item | How it is covered |
|---|---|
| Real end-to-end slice | `infra/terraform/` (16 resources, 18 with alerts + budget). `make tf-test` uploads a sample, waits for the output and saves evidence. The bash fallback `cloud/aws/deploy.sh` builds the same slice; both share `cloud/aws/smoke_test.sh`. |
| IAM / least privilege | One role, prefix-scoped S3 actions, its own log group and DLQ, no `*` resources (`infra/terraform/iam.tf`). S3 may invoke only from this bucket and account. |
| Retries, failures, safe reruns | Async retries + DLQ; the handler re-raises errors; outputs keyed by `VersionId` (idempotent); local pipeline reruns are upserts with content hashes. |
| Logging / monitoring | One structured JSON log line per event, 14-day retention, two alarms → SNS email (`monitoring.tf`). |
| Data / model versioning | S3 versioning (+30-day expiry of old versions), lineage fields in every output, raw-file manifests with SHA-256; `models/model_card.json`, Lambda versions published on every change. |
| Cost controls | Free tier only, arm64, 256 MB, 60 s, reserved concurrency 5, USD 5 budget at 20%/80%, `force_destroy` + `make tf-destroy`, teardown check in the checklist. |
| Security scans | `checkov` 56 passed / 0 failed / 10 justified skips ([`infra/terraform/SECURITY_NOTES.md`](infra/terraform/SECURITY_NOTES.md)); `tflint` clean; gitleaks and detect-secrets clean. |
| CI/CD | `.github/workflows/ci.yml`: ruff, offline pipeline, pytest, terraform fmt/validate/test, tflint, checkov, Docker build + health check. `deploy.yml`: manual, GitHub OIDC (no stored keys), opt-in (`infra/terraform/github_oidc.tf.example`). `ci.yml` passes on GitHub ([first run](https://github.com/Harshitraiii2005/recobee-movie-intelligence/actions/runs/46709736673): python, terraform and docker jobs green; checkov 56 passed / 0 failed). `deploy.yml` is linted, not run. |
| Deployment instructions / teardown | [`docs/DEPLOY_CHECKLIST.md`](docs/DEPLOY_CHECKLIST.md) and [`infra/terraform/README.md`](infra/terraform/README.md). |
| Orchestration, SageMaker, Bedrock, GCP | Step Functions ASL, the SageMaker entry point and the Bedrock smoke test, plus the GCP mapping and trade-off, in [`cloud/aws/README.md`](cloud/aws/README.md). |

## 10. Implemented vs mocked vs future work

| Implemented | Mocked or simplified | Future work |
|---|---|---|
| Full local pipeline, validation logs, upserts, 10 tests + 3 Terraform tests | Without `MONGO_URI` the pipeline falls back to in-memory `mongomock` (the Atlas run is verified, see §4) | ID-based joins (IMDb/TMDB IDs) to recover the 48 unmatched titles |
| 6 charts, 7 insights, buzz weight-sensitivity check, model with baselines, explainability and a model card | LLM uses the deterministic mock provider (Bedrock code path implemented, not executed) | Dated pre-release trailer snapshots through the YouTube API adapter |
| Grounded LLM with 4 checks and a fallback | Step Functions designed; SageMaker entry point and Bedrock smoke test runnable but not run in AWS | Genre/budget-normalised buzz and calibration |
| Dashboard with 4 views, Dockerfile (non-root, health check) | Dashboard hosted on Streamlit Community Cloud ([live](https://recobee-movie-intelligence-1.streamlit.app/)), not on AWS App Runner (App Runner has no free tier); `deploy.yml` (OIDC) written and linted, not run | Lambda alias (`live`) for one-step rollbacks; remote Terraform state |
| AWS slice in Terraform (alarms, SNS, budget) with a bash fallback, shared smoke test, failure-path test; Lambda buzz on the full-data scale | Teardown after the review; the live failure-path run (`make tf-test-failure`) is optional and not yet run | Data-quality gate (for example, more than 5% rejects fails the run); RAG comparables for the summaries |

## 10a. Design trade-offs and review notes

- **One record end to end:** `notebooks/01_record_walkthrough.ipynb` follows *Annabelle* from the raw file and manifest through
  validation, features, Mongo upsert and re-run, the model score and the LLM summary, all of which appear in the dashboard's Movie detail tab.
- **Buzz-score design and validation:** percentile ranks so that no single heavy-tailed count dominates; weights favour reach
  (views) and then active engagement; signals that are missing are re-weighted, not zero-filled. Checks: it correlates with vote count (rho 0.34)
  but not with rating, as expected for an attention metric; the top-10 list passes a sanity check (Annabelle, Ant-Man, Age of Ultron); and moving any weight by ±0.05
  keeps the ranking almost identical (Spearman ≥ 0.9987, `reports/buzz_sensitivity.json`), so the result does not hinge on the exact weights.
- **Duplicates:** (title, year) duplicates keep the latest/highest snapshot and log the others; Mongo `_id` upserts make reruns no-ops.
  **Late-arriving data:** a new snapshot of an existing title has the same `_id` but a different content hash, so it updates in place and bumps
  `updated_at`, and downstream consumers read `changed_since(watermark)`. Late TMDB metadata fills previously null fields on the next run.
  **Failures:** download retries with backoff; cached raw files allow `--offline` reruns; in AWS, Lambda retries twice, then the event goes to the DLQ,
  and Step Functions has a retry or catch on every step.
- **Why a classifier on ROI and not "high vs low buzz":** predicting a threshold of buzz_score from its own components would be circular.
  ROI is a real outcome, and the result (buzz alone is about 0.56 AUC) is an honest and useful finding.
- **First three improvements before production:** (1) ID-based joins and dated *pre-release* trailer snapshots from the YouTube API,
  which fixes both the 21% unmatched titles and the timing-leakage risk; (2) budget- and genre-normalised buzz with a calibrated model,
  retrained on more seasons; (3) the production hardening still missing after the Terraform/CI work: remote state with locking,
  OIDC deploys behind an approval, a Lambda alias for rollbacks, and a data-quality gate (for example, more than 5% rejects fails the run).

## 11. Use of AI tools (disclosure)

I used an AI coding assistant extensively for this assignment. It generated most of the code (pipeline, features, model,
LLM module, dashboard, Lambda and deploy scripts) and drafted the documentation, working from my instructions and the brief.
A second pass, also done with the AI assistant from my written brief, added the Terraform slice and its tests, CI and pre-commit,
the diagrams, the requirements traceability, the Lambda buzz-reference fix, the buzz sensitivity check and the model card. The
assistant ran the local checks (tests, linters, security scans), the MongoDB Atlas verification and read-only AWS checks (identity,
listings, `terraform plan`). I set up the AWS and Atlas accounts and run the deployment and teardown myself
([`docs/DEPLOY_CHECKLIST.md`](docs/DEPLOY_CHECKLIST.md)). I directed the scope and choices, reviewed the code and outputs, and checked the
quoted numbers against the generated reports (`reports/*.json`). I am happy to walk through, defend or change any part of it
in the follow-up discussion.
