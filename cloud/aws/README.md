# AWS slice: S3 → Lambda → S3

**Two ways to deploy the same slice.** The primary path is Terraform in [`infra/terraform/`](../../infra/terraform/README.md), which also
adds two CloudWatch alarms and an SNS email topic. `deploy.sh` / `teardown.sh` (bash + AWS CLI) are kept as a **no-Terraform fallback**.
Both run the same end-to-end check, `smoke_test.sh`. Step-by-step run, screenshots and teardown proof: [`docs/DEPLOY_CHECKLIST.md`](../../docs/DEPLOY_CHECKLIST.md).
Status: deployed and tested live on 1 Dec 2026 in ap-southeast-2, the account's home region ([`evidence/`](evidence/README.md), written by the scripts).

**What it does.** When a raw CSV lands in `s3://<bucket>/raw/csm/`, S3 triggers the `recobee-raw-processor` Lambda. The Lambda
validates every row (same rules as the local pipeline) and computes the engagement and buzz features. It writes
`processed/csm/<file>__<version>.json` (the clean records plus lineage metadata) and `rejects/csm/<file>__<version>.jsonl`
(one line per rejected or corrected value, with the reason).

![deployed slice](../../architecture/deployed_slice.png)

Full production workflow: [`architecture/architecture_aws_icons.png`](../../architecture/architecture_aws_icons.png).

## Run it (about 10 minutes, free tier)

**Terraform (primary).** From the repository root, in CloudShell or anywhere with AWS credentials:
```bash
make tf-init && make tf-plan && make tf-apply   # 16 resources (18 with alert_email + enable_budget in terraform.tfvars)
make tf-test                                    # upload sample -> wait for processed/ -> evidence in cloud/aws/evidence/
make tf-test-failure                            # optional: broken CSV -> 2 retries -> DLQ -> alarms
make tf-destroy
```

**Bash fallback** (no Terraform; prerequisites: AWS CLI v2, `zip`, `python3`):
```bash
cd cloud/aws
./deploy.sh                        # optional: ALERT_EMAIL=you@example.com ./deploy.sh  (adds a USD 5 budget alert)
./teardown.sh                      # deletes every object version, the bucket, the function, the role, the DLQ, the log group and the budget
```
`deploy.sh` creates the resources and then runs `smoke_test.sh`. The smoke test uploads `sample_data/csm_sample_40.csv` (40 real rows plus
2 deliberately broken rows), waits for the output, prints it, tails the CloudWatch logs and re-invokes the function with the same event
to show the idempotency skip. It fails loudly if any step does not happen. Do not mix the two paths: they use the same resource names,
so tear one down before deploying with the other.

The 5 screenshots to take, and where to save them, are listed in [`docs/DEPLOY_CHECKLIST.md`](../../docs/DEPLOY_CHECKLIST.md) §5.

## Production-readiness choices

| Concern | Choice in this slice |
|---|---|
| **IAM** | A dedicated execution role (`iam/lambda-policy.template.json` for bash, the same statements in `infra/terraform/iam.tf`). Its inline policy allows only `GetObject` on `raw/*`, `PutObject` on `processed/*` and `rejects/*`, `ListBucket` limited to the `processed/` prefix (so the idempotency `HEAD` returns 404 instead of 403), log writes to this function's log group, and `SendMessage` to this function's DLQ. There are no wildcards on services or buckets. |
| **Secrets** | The slice needs none. In the full design, the TMDB/YouTube keys and the Mongo URI live in Secrets Manager and are read at cold start by the role. Nothing is in code or in env files that get committed. |
| **Retries / failures** | S3 → Lambda is asynchronous: 2 automatic retries, a 1-hour maximum event age, then the event goes to the SQS dead-letter queue (kept 14 days). The handler re-raises errors so that retries actually happen. |
| **Idempotency** | The output key includes the input object's `VersionId`. If the output already exists, the function logs `already processed` and exits, so S3's at-least-once delivery and retries cannot create duplicates. |
| **Logging / monitoring** | One structured JSON log line per event (rows in/out, rejects, duration, source version), queryable in CloudWatch Logs Insights. Logs are kept for 14 days. Terraform adds CloudWatch alarms on `Errors > 0` and on DLQ `ApproximateNumberOfMessagesVisible > 0`, both publishing to the SNS topic `recobee-alerts` (email). |
| **Versioning / lineage** | The bucket is versioned, with noncurrent versions expiring after 30 days. Every output records source bucket, key, VersionId, ETag and processing time, plus the Lambda function name and version. Each deploy publishes an immutable Lambda version. Models: `models/model_card.json` (artifact SHA-256, data hashes, git SHA, params, metrics). |
| **Consistent scores** | `buzz_score` ranks each signal against `lambda_processor/buzz_reference.json`, the full dataset's distribution written by `python -m src.pipeline`, so cloud and local scores are identical (tested) instead of being relative to each upload. |
| **Security** | Public access is blocked on the bucket, SSE-S3 encryption is on by default, and all resources are tagged `project=recobee-assignment`. |
| **Cost control** | Python stdlib only (a zip of a few KB, running on arm64/Graviton, which is cheaper), 256 MB memory, 60 s timeout, reserved concurrency of 5 (a blast-radius cap), an optional USD 5 budget alert, and a teardown script. Expected cost for this demo: **USD 0.00** (well inside the free tier: 1M Lambda requests, 5 GB S3, 1M SQS requests). |

## Full production design (not deployed)

`stepfunctions/pipeline.asl.json` defines the daily orchestration, triggered by EventBridge Scheduler: **Ingest** Lambda
(retries with backoff; a source watermark skips unchanged sources) → **Choice**: if nothing changed, stop → **Map** over the new raw files,
running this same processor → **LoadMongo** (upserts into MongoDB Atlas) → **SageMaker Processing** job (weekly retrain and daily
batch scoring; model artifacts versioned in S3) → **Bedrock** summaries, only for titles whose metrics hash changed. Any failure
goes to SNS, but an LLM failure does not fail the run, because the dashboard falls back to template text. The dashboard runs on
App Runner (or ECS Fargate) and reads from Atlas.

**Model serving.** At this scale (hundreds of titles a day), batch scoring inside the pipeline is cheaper and simpler than a
real-time SageMaker endpoint, which costs money 24/7. A serverless endpoint or a Lambda that loads `hit_model.joblib` would cover
on-demand scoring.

## GCP equivalents

| AWS | GCP |
|---|---|
| S3 (versioned) | Cloud Storage (object versioning) |
| Lambda + S3 trigger | Cloud Run functions + Eventarc `object.finalized` trigger |
| SQS DLQ | Pub/Sub dead-letter topic |
| Step Functions + EventBridge Scheduler | Cloud Workflows + Cloud Scheduler (or Cloud Composer for heavier DAGs) |
| SageMaker Processing / endpoints | Vertex AI custom jobs / endpoints |
| Bedrock (Claude) | Vertex AI Model Garden (Claude on Vertex or Gemini) |
| Secrets Manager | Secret Manager |
| CloudWatch Logs | Cloud Logging / Monitoring |
| App Runner | Cloud Run |

**Trade-off.** I chose AWS because the account was available and Bedrock offers Claude models in the same IAM boundary as the
data. GCP's Cloud Run is a simpler place to host the Streamlit app (one container, scales to zero), and BigQuery would be a strong
alternative to MongoDB for the analytical queries. Either cloud fits this workload. The deciding factor in practice is where the
company's data and identity setup already lives.
