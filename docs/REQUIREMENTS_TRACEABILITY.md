# Requirements traceability

Every requirement in the brief (*Recobee ML Engineer Offline Assignment*: Parts A–G, the submission checklist, the §7 rules and the
§8 follow-up topics), where it is met, and how it was checked. **Status:** ✅ done · ⚠️ partial (reason given) · ❌ missing.
"How verified" lists only checks that were actually run, on 1 Dec 2026 (macOS, Python 3.12.13, Terraform 1.17.2), unless it says otherwise.
The AWS slice was deployed and tested live on 1 Dec 2026 (ap-southeast-2); evidence in [`cloud/aws/evidence/`](../cloud/aws/evidence/README.md).

Shorthand: `make all` = pipeline → EDA → model → LLM samples → `pytest` (10 passed). `make tf-check` = `terraform fmt -check`, `validate`
and `terraform test` (3 passed, mocked AWS provider).

## Part A: data ingestion and pipeline

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| Reusable Python pipeline that collects public data for at least 30–50 movies | `src/pipeline.py` (`run`), `src/ingestion/fetch.py` (`fetch_all`) | `make all` → "done: 231 movies, 183 with TMDB metadata" | ✅ |
| Self-sourced, permitted data; terms, rate limits and attribution respected; no prohibited scraping | README §2, `configs/config.yaml` `sources`, `data/raw/<source>/manifest.json` (URL, access time, SHA-256, licence) | Read the manifests; static public mirrors only, optional API adapters need user keys | ✅ |
| Minimum fields: movie_id, movie_name, release_date, genre, language, cast, director, imdb_rating, num_votes, trailer_views, trailer_likes, source, ingestion_timestamp | `data/processed/movie_features.json`, README §4 example document | Listed the record keys: all present (metadata null for the 48 titles without a TMDB match, logged) | ✅ |
| Ingestion, validation, transformation and persistence in separate reusable modules | `src/ingestion/`, `src/transformation/validate.py`, `src/transformation/merge.py`, `src/features/build.py`, `src/database/mongo.py` | Code review | ✅ |
| Missing, duplicate, malformed and inconsistent records handled; failures logged, not silently dropped | `validate_csm`, `write_rejects` → `data/rejects/*.jsonl`; Lambda `validate` → `rejects/` | `test_validation_logs_instead_of_silently_dropping`, `test_validate_logs_and_nulls_bad_values` | ✅ |
| No hard-coded keys, paths, ranges or thresholds (config or env) | `configs/config.yaml`, `src/config.py`, `.env.example`; Terraform `variables.tf` | Code review; gitleaks + detect-secrets clean | ✅ |
| Raw and processed data stored separately | `data/raw/` (immutable, hash-named) vs `data/processed/`; Mongo `movies_raw` vs `movie_features`; S3 `raw/` vs `processed/` | `ls data/raw data/processed`; `reports/mongo_queries.md` | ✅ |
| Safe to rerun; incremental ingestion / upserts explained | `fetch_source` (store only on hash change), `mongo.upsert` (content hash, `updated_at`), README §3 | `test_upsert_is_rerun_safe_and_incremental`; rerun logs `unchanged` | ✅ |
| Tests for at least two transformation or validation rules | `tests/test_transformations.py` (6), `tests/test_lambda.py` (4) | `pytest -q` → 10 passed | ✅ |
| Bonus: incremental load by watermark or unique ID | `data/processed/_watermark.json`, `mongo.changed_since`, `_id` upserts | Upsert test; query 5 in README §4 | ✅ |

## Part B: MongoDB and data modelling

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| Schema for raw records and processed features | README §4, `src/database/mongo.py` | Code review; example document in README | ✅ |
| Insert/upsert | `mongo.upsert` | `test_upsert_is_rerun_safe_and_incremental`; rerun on Atlas wrote 0 documents | ✅ |
| At least 3 meaningful queries including an aggregation | `top_buzz`, `holiday_releases_by_genre`, `genre_buzz_aggregation` (`$unwind`/`$group`), `monthly_buzz_aggregation`, `changed_since` | `make all` regenerates `reports/mongo_queries.md` (byte-identical to the submitted version) | ✅ |
| Indexing for common filters | `INDEXES` in `mongo.py`, README §4 rationale | `ensure_indexes` runs in every pipeline run | ✅ |
| Atlas or local MongoDB, or documented mock; no credentials submitted | **MongoDB Atlas M0** (AWS Mumbai) via `MONGO_URI` in the git-ignored `.env`; `mongomock` fallback when unset | Pipeline run twice on Atlas: `upserted: 231`, then `unchanged: 231`; `python -m src.database.mongo` → `reports/mongo_atlas_check.json` (MongoDB 8.0.39, 231 + 231 docs, all indexes, `changed_since` = 0). The URI is not in the repo or the zip | ✅ |

## Part C: features and EDA

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| Clean analysis-ready dataset with the logic of every derived feature | `data/processed/movie_features.{csv,json}`, `FEATURES` in `src/features/build.py`, README §5 | Shown in the dashboard's definitions tab | ✅ |
| `buzz_score`: documented, normalised | `buzz_score` (weighted percentile ranks, re-weighting of missing signals) | `test_buzz_score_reweights_missing_signals`; sensitivity: Spearman ≥ 0.9987 under ±0.05 weight changes (`reports/buzz_sensitivity.json`) | ✅ |
| `engagement_rate` with safe handling of zero or missing views | `engagement_rate` / `_safe_div` | `test_engagement_rate_handles_zero_and_missing_views` | ✅ |
| `star_power` proxy with stated limitations | `star_power` (pre-release cast history only), README §5, insight 4 | Code review | ✅ |
| `release_month`, `is_holiday_release` with a documented calendar | `holiday_flag`, `features.holiday_windows` in config | `test_holiday_flag_uses_configured_windows` | ✅ |
| At least two additional features | `like_ratio`, `comments_per_1k_views`, `star_prior_rating`, `is_sequel`, `log_budget` | Present in `movie_features.json` | ✅ |
| Q1 genres with the highest engagement or buzz | Fig. 01, insight 1, `eda_stats.json` `genre` | `make all` reproduces `eda_stats.json` byte-identically | ✅ |
| Q2 engagement vs ratings / votes | Fig. 02, insight 2 | same | ✅ |
| Q3 release month vs buzz | Fig. 03, insight 3 | same | ✅ |
| Q4 star_power vs buzz | Fig. 04, insight 4 | same | ✅ |
| Q5 outliers and explanations | Fig. 05, insights 5–6 | same | ✅ |
| At least 4 visualisations | 6 figures in `reports/figures/` | Regenerated and inspected (same numbers; fonts differ by machine) | ✅ |
| 5–7 insights, each with evidence and a business implication | `reports/insights.md` (7) | Numbers cross-checked against `eda_stats.json` | ✅ |

## Part D: classical ML

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| One clearly defined problem and why it helps Recobee | Classification *hit = gross ≥ 2× budget*, README §6, `train.py` docstring | Code review | ✅ |
| A baseline and an ML model | Majority class, buzz-only logistic regression, logistic regression, random forest | `reports/model_report.json` | ✅ |
| Train/test split and metrics suited to the task | Temporal hold-out (2014 → 2015) + stratified 5-fold CV; ROC-AUC, PR-AUC, balanced accuracy, F1, Brier | `make all`; README table matches the report to 2 decimals | ✅ |
| Feature selection, leakage risks, class imbalance explained | README §6; `leakage_blocklist` asserted absent in `make_xy`; class weights | The assertion runs on every training run | ✅ |
| Performance plus at least one explainability output | Permutation importance + standardised coefficients, Fig. 06, per-title top factors | `model_report.json`, dashboard | ✅ |
| Limitations: small n, true outcome vs proxy | README §6 | Code review | ✅ |
| Prediction timestamp stated; no post-prediction inputs | `model.prediction_point` in config, blocklist | Assertion in `make_xy` | ✅ |
| (Extra) Model versioning | `models/model_card.json` from `write_model_card` (artifact SHA-256, data hashes, git SHA, params, metrics, versions) | Generated by `make all` and by the SageMaker entry point (run locally) | ✅ |

## Part E: LLM / GenAI

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| A small LLM capability, or an implementation-ready design | `src/llm/summary.py`: `MockProvider` (runs) and `BedrockProvider` (Converse API) | `make all` → `reports/llm_samples/sample_summaries.json` | ✅ |
| Prompt, input schema, output format, at least two quality checks | System/user templates, `build_input`, strict JSON schema, `quality_checks` (schema, numeric grounding, claim guard, injection guard) | `reports/llm_samples/quality_check_demo.json` shows a hallucinated and an injected output rejected | ✅ |
| How Bedrock would be used; secrets and configuration | `BedrockProvider`, `config.yaml` `llm`, IAM-role credentials, Secrets Manager; `cloud/aws/bedrock_smoke_test.py` | Code review. **Bedrock never invoked** (no model access in the account); the brief allows a mocked interface | ✅ |
| Where embeddings / RAG help | README §7 (comparable-title retrieval with cited record IDs) | Design only, as the brief allows | ✅ |
| Hallucination, unsupported claims, prompt injection, privacy, cost/latency | README §7, quality checks, template fallback, cost estimate, payload-hash cache | Demo file above | ✅ |
| No exposed keys; prompt + sample I/O + mock if no hosted LLM | Mock provider, sample outputs, env-only config | gitleaks + detect-secrets clean | ✅ |

## Part F: dashboard

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| Streamlit dashboard | `dashboard/app.py` | Streamlit `AppTest` run on exactly the Docker image's file set: 0 exceptions, 4 tabs | ✅ |
| Top trending titles and a buzz leaderboard | Tab "Leaderboard" | Screenshot `docs/screenshots/01_leaderboard.png` | ✅ |
| Filters for genre, language, release month | Filter row | Screenshot 01 | ✅ |
| Genre and release-period comparisons | Tab "Genre & release timing" | Screenshot 02 | ✅ |
| Movie-level detail with input signals and derived features | Tab "Movie detail" | Screenshot 03 | ✅ |
| Model score with a short explanation / top factors | Out-of-fold probability + top factors in Movie detail | Screenshot 03 | ✅ |
| Clear labels, units, data freshness, missing-value treatment | Header caption (freshness, "—" for missing), axis units | Screenshots | ✅ |
| Helps a team decide what to investigate | "Investigate" flags (⚠️ high buzz / low probability, 💡 sleeper) | Screenshot 01 | ✅ |

## Part G: cloud and system design

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| Real deployment of at least one end-to-end slice (upload → Lambda → persisted output) | `infra/terraform/` (primary), `cloud/aws/deploy.sh` (fallback), `cloud/aws/smoke_test.sh` | **Deployed and tested live on 1 Dec 2026** in ap-southeast-2: `make tf-apply` (18 resources), `make tf-test` PASS. An upload to `raw/` triggered the Lambda (~3.1 s), which wrote `processed/` (42 rows in, 41 out, lineage with the input `VersionId`) and `rejects/` (3 reasons); re-sending the event returned `skipped`. Evidence: [`cloud/aws/evidence/`](../cloud/aws/evidence/README.md). Offline: `make tf-check`, mocked `terraform test` | ✅ |
| One-page architecture diagram of the full production workflow | `architecture/architecture_aws_icons.png` (A4), `architecture/architecture.mmd` → `.png`, `architecture/deployed_slice.png` | Rendered and inspected; downscaled to A4 at 150 dpi and still legible | ✅ |
| S3 for raw files, processed data and model artifacts | `s3.tf` (`raw/`, `processed/`, `rejects/`); `models/<run-id>/` designed | `terraform test` (versioning, lifecycle, public-access block) | ✅ |
| Lambda for event-driven processing | `lambda.tf`, `cloud/aws/lambda_processor/handler.py` | 4 Lambda tests | ✅ |
| Step Functions orchestration (ingest → transform → train/score → output) | `cloud/aws/stepfunctions/pipeline.asl.json` (retries + catches on every step) | Design, valid JSON; not deployed | ✅ (designed) |
| SageMaker for training / batch inference | `cloud/aws/sagemaker/train_entry.py` + README | Ran locally with container-style paths: produces model, report, model card, scores | ✅ (runnable stub) |
| Bedrock for grounded summaries | `BedrockProvider`, `cloud/aws/bedrock_smoke_test.py` | Not executed (no model access) | ✅ (stub, not run) |
| MongoDB hosting choice | Atlas M0, README §9 and `cloud/aws/README.md` | Design | ✅ |
| GCP equivalents and one trade-off | `cloud/aws/README.md` "GCP equivalents" | Read | ✅ |
| IAM / least privilege | `iam.tf` (no `*` resources), `source_account` on the S3 permission | checkov 56 passed / 0 failed; tflint clean | ✅ |
| Retries and failure handling | Event invoke config (2 retries, 1 h), DLQ, handler re-raises; ASL retries | `terraform test`; on the live function `get-function-event-invoke-config` reads back 2 retries / 3600 s and the DLQ is attached. The live failure-path run (`make tf-test-failure`) is optional and not run yet | ✅ |
| Logging and monitoring | JSON log line per event, 14-day log group, alarms on errors and DLQ depth → SNS email | `terraform test`, checkov | ✅ |
| Data versioning | S3 versioning + 30-day expiry, lineage fields (input `VersionId`, ETag), raw manifests with SHA-256 | Lambda e2e test asserts `source_version` | ✅ |
| Model versioning | `models/model_card.json`, published Lambda versions | Generated by `make all` | ✅ |
| Cost controls and budget alerts | Free tier, arm64, 256 MB, reserved concurrency, USD 5 budget (20%/80%), destroy target | `terraform test` (budget switch); `SECURITY_NOTES.md` | ✅ |
| Safe reruns | Idempotency by `VersionId`, content-hash upserts | Lambda e2e test (second invoke "skipped"), upsert test | ✅ |
| Working endpoint / app URL "where appropriate" | Dashboard live at [https://recobee-movie-intelligence-1.streamlit.app/](https://recobee-movie-intelligence-1.streamlit.app/) (Streamlit Community Cloud, from `main`); the S3 → Lambda slice is event-driven, so its "endpoint" is the bucket's `raw/` prefix; `Dockerfile` ready for App Runner / Cloud Run | Loaded in a headless browser on 2 Dec 2026: title, freshness caption, 4 KPIs, 4 tabs, leaderboard, 0 exceptions | ✅ |
| Deployment instructions | `docs/DEPLOY_CHECKLIST.md`, `infra/terraform/README.md`, `cloud/aws/README.md` | Commands dry-run with `make -n`; scripts pass `bash -n` + shellcheck | ✅ |
| Logs or screenshots as evidence | `cloud/aws/evidence/` (written only by the scripts), `docs/screenshots/aws_*.png` | Live-run files in [`cloud/aws/evidence/`](../cloud/aws/evidence/README.md): apply output, state list, Lambda output, rejects, S3 listing, CloudWatch logs including the idempotent skip (account ID masked), plus console screenshots `docs/screenshots/aws_01_s3_output.png` … `aws_05_terraform.png` (S3 output, Lambda with its S3 trigger, CloudWatch log group, IAM role, Terraform apply + state) | ✅ |
| Teardown / cleanup guide | `make tf-destroy`, `teardown.sh`, tag-based check in the checklist §7 | `force_destroy` asserted in `terraform test`. The slice stays up until the review (about USD 0 per month), then `make tf-destroy` and the tag-based check run | ✅ (destroy after the review) |
| CI/CD (asked for in phase 2) | `.github/workflows/ci.yml`, `deploy.yml`, `github_oidc.tf.example`, `.pre-commit-config.yaml` | actionlint clean; all 7 pre-commit hooks pass (in a throwaway git copy); OIDC example passes validate, tflint, checkov. `ci.yml` green on GitHub on the first run ([run](https://github.com/Harshitraiii2005/recobee-movie-intelligence/actions/runs/46709736673): ruff, pipeline, 10 tests, terraform fmt/validate/test, tflint, checkov 56/0, Docker build + health check). `deploy.yml` not run (needs remote state + OIDC role) | ✅ |

## Submission checklist

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| Complete source code with a clear folder structure | Repository layout follows the brief's §4 suggestion, plus `infra/`, `docs/`, `.github/` | — | ✅ |
| README: setup/run, assumptions, data sources, pipeline flow, trade-offs | `README.md` §1–3, §10a | `make all` from the README commands | ✅ |
| Raw + processed data, reproducible fetch, URLs, access dates, terms, attribution | `data/raw/*/manifest.json`, README §2 | `python -m src.pipeline --offline` | ✅ |
| MongoDB schema and sample queries / aggregation | README §4, `reports/mongo_queries.md` | Regenerated | ✅ |
| EDA notebook or scripts, visualisations, 5–7 insights | `src/eda/run_eda.py`, `notebooks/01_record_walkthrough.ipynb`, `reports/` | Regenerated | ✅ |
| Trained model or training script, evaluation, explainability | `models/hit_model.joblib`, `model_card.json`, `src/models/train.py`, `model_report.json`, Fig. 06 | Regenerated | ✅ |
| LLM prompt/design, sample output, quality and safety notes | `src/llm/`, `reports/llm_samples/`, README §7 | Regenerated | ✅ |
| Dashboard source code and screenshots | `dashboard/app.py`, `docs/screenshots/` | AppTest | ✅ |
| Cloud architecture diagram / design note with AWS services and GCP equivalents | `architecture/`, README §9, `cloud/aws/README.md` | Rendered | ✅ |
| Note on what is implemented, mocked or future work | README §10 | Updated in phase 2 | ✅ |

## §7 rules

| Requirement | Where satisfied | How verified | Status |
|---|---|---|---|
| Python as the primary language | All pipeline, ML, LLM, dashboard and Lambda code | — | ✅ |
| Data self-sourced and documented (URLs, access dates, fields, licences, limitations) | README §2, manifests | — | ✅ |
| Solution runnable locally | `make all` (about 1 minute), `make dashboard` | `make all` run from a clean state | ✅ |
| No expensive resources; free tier; budget alerts; delete billable resources | Free-tier design, budget, `force_destroy`, teardown check | Live budget of USD 5 with 20%/80% emails and a confirmed SNS subscription; free-tier services only; deletion after the review | ✅ |
| Disclose AI assistance and what was designed, implemented and validated by me | README §11 (updated for phase 2) | States what the AI assistant generated and what I directed, reviewed and ran | ✅ |
| ZIP/repository + README incl. data sources, deployment URL **or evidence**, diagram, cleanup steps | `make zip`; evidence folder | `make zip`; GitHub repository; live evidence in `cloud/aws/evidence/` | ✅ |
| Be ready to walk through design and code | `notebooks/01_record_walkthrough.ipynb`, this document | — | ✅ |
| "A purely conceptual diagram without a deployed component will not receive full marks" | Terraform slice + smoke test | The S3 → Lambda → S3 slice is deployed and tested live (see Part G) | ✅ |

## §8 follow-up discussion topics

| Topic | Where it is answered | Status |
|---|---|---|
| One record from ingestion to dashboard | `notebooks/01_record_walkthrough.ipynb` (*Annabelle*), README §10a | ✅ |
| Buzz-score design and validation | README §5 and §10a, `reports/buzz_sensitivity.json`, Lambda parity test | ✅ |
| Leakage prevention and metric choice | README §6, `make_xy` assertion | ✅ |
| Duplicates, late-arriving data, failures | README §3 and §10a, `validate_csm`, `mongo.upsert`, DLQ + alarms | ✅ |
| Moving the local workflow to AWS, and what each service does | README §9 steps 1–8, `cloud/aws/README.md` | ✅ |
| LLM prompt, grounding and hallucination detection | README §7, `quality_checks` | ✅ |
| First three improvements before production | README §10a | ✅ |

## Fixed during phase 2 (were ⚠️)

- **MongoDB only on mongomock:** verified on Atlas M0. A rerun writes nothing, and the indexes and queries run on the real server.
- **Lambda buzz relative to the batch:** a 1-row upload scored 100. The Lambda now ranks against `buzz_reference.json` (the full dataset's
  distribution, written by the pipeline and shipped in the zip). Lambda and local scores are identical for all 40 sample titles
  (`test_buzz_uses_reference_scale_not_batch`). This option was simpler than documenting the caveat, which would have left the bug in place.
- **Buzz validation was "next step":** weight perturbation ±0.05 → `reports/buzz_sensitivity.json` (min Spearman 0.9987, top-10 overlap ≥ 9).
- **Model versioning:** `models/model_card.json`.
- **No IaC, alarms or CI:** Terraform slice with alarms, SNS and budget; CI and pre-commit.
- **README claimed deployment evidence in `cloud/aws/evidence/` that did not exist:** the claim was removed and the status is now "pending".
- **SageMaker entry point moved `data/processed/model_scores.csv` away when run as documented:** it now copies the file.

## Gaps I could not close

1. ~~Live AWS deployment and evidence~~: closed on 1 Dec 2026 in ap-southeast-2 (the account's home region; see Part G). Still to do after
   the review: `make tf-destroy` and the teardown check.
2. ~~MongoDB on a real server~~: closed on 1 Dec 2026 with Atlas M0 (see Part B).
3. ~~CI has never run on GitHub~~: closed on 1 Dec 2026, the first run passed ([run](https://github.com/Harshitraiii2005/recobee-movie-intelligence/actions/runs/46709736673)).
4. **The Docker image was not built locally** (Docker daemon not running). CI builds it and the health check passes on GitHub. LocalStack was skipped because it needs Docker.
5. **Bedrock was never invoked, no SageMaker job was launched (cost), and Step Functions is not deployed.** These are designs and runnable stubs.
6. ~~No public dashboard URL~~: closed, the dashboard is live at https://recobee-movie-intelligence-1.streamlit.app/
7. **Data limits are unchanged:** 48 titles have no TMDB match (an ID-based join is the fix), the trailer snapshot timing is unknown, and gross is domestic only.
8. **The Mermaid `architecture.png` is wide and meant for screens;** the A4 version is `architecture_aws_icons.png`. Headless Chrome renders the Mermaid text in a serif font.
9. **The random forest's 3rd decimal varies across machines** (±0.001); the 2-decimal figures in the README are stable.
