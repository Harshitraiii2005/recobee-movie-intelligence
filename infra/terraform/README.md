# Terraform: the deployed AWS slice (primary deployment path)

This folder is infrastructure as code for the real, end-to-end slice: **S3 `raw/*.csv` → Lambda `recobee-raw-processor`
→ S3 `processed/` + `rejects/`**. It includes the failure path (2 async retries → SQS dead-letter queue → CloudWatch
alarms → SNS email) and cost controls. It creates the same slice as `cloud/aws/deploy.sh`, which remains as a
no-Terraform fallback, and adds the alarms and SNS topic.

**Time:** about 10 minutes in AWS CloudShell. **Expected cost:** USD 0.00 (everything is inside the free tier for this
volume). **Region:** `ap-south-1` by default.

## What it creates (16 resources, 18 with alerts and budget enabled)

| File | Resources | Notes |
|---|---|---|
| `s3.tf` | bucket `recobee-movie-intel-<account>-<region>`, public access block, SSE-S3, versioning, lifecycle | `force_destroy = true` (see below); noncurrent versions expire after 30 days |
| `iam.tf` | role `recobee-raw-processor-role` + inline policy `recobee-raw-processor-least-privilege` | same statements as `cloud/aws/iam/lambda-policy.template.json`; no `*` resources |
| `lambda.tf` | function (python3.12, arm64, 256 MB, 60 s, `publish = true`, reserved concurrency 5), event invoke config (2 retries, 1 h max age), DLQ (14 days, SSE-SQS), log group (14 days), S3 invoke permission, bucket notification (`raw/` + `.csv`) | zip = `handler.py` + `buzz_reference.json` |
| `monitoring.tf` | SNS topic `recobee-alerts`, email subscription (if `alert_email`), alarm on Lambda `Errors > 0`, alarm on DLQ `ApproximateNumberOfMessagesVisible > 0`, optional USD 5 budget (emails at 20% and 80%) | |
| `outputs.tf` | bucket, function name/ARN/version, DLQ URL, log group, topic ARN, a ready-to-paste test command | |

Every resource gets the tags `project=recobee-assignment` and `managed-by=terraform` through `default_tags`.

**Differences from `deploy.sh`, all deliberate:** the alarms and SNS topic exist only here; the budget notifies at 20% and 80%
(the bash version only at 20%); the lifecycle rule also aborts incomplete multipart uploads after 7 days; Terraform only
publishes a new Lambda version when the code or configuration changes (bash publishes one on every run).

## Run it (CloudShell, ap-south-1)

The step-by-step version with screenshots is in [`docs/DEPLOY_CHECKLIST.md`](../../docs/DEPLOY_CHECKLIST.md).

```bash
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars   # set alert_email; optional
make tf-init        # downloads the AWS + archive providers (versions pinned in .terraform.lock.hcl)
make tf-plan        # review: 16 to add (18 with alerts + budget)
make tf-apply       # type "yes"; then click the SNS confirmation email if you set alert_email
make tf-test        # uploads the sample CSV, waits for processed/ output, saves evidence to cloud/aws/evidence/
make tf-test-failure  # optional, ~4 min: broken CSV -> 2 retries -> DLQ -> alarms (proves the failure path)
make tf-destroy     # removes everything, including all object versions in the bucket
```

**Checks that need no AWS account** (also run in CI): `make tf-check` runs `fmt -check`, `init -backend=false`,
`validate` and `terraform test`. `tests/slice.tftest.hcl` plans against a mocked AWS provider and asserts that names,
runtime, memory, timeout, retries, trigger filter, retention and the optional switches match `deploy.sh`.
`tflint` (config in `.tflint.hcl`) and `checkov -d infra/terraform` both pass. Accepted checkov findings are justified
inline and in [`SECURITY_NOTES.md`](SECURITY_NOTES.md).

## Design choices

- **`force_destroy = true` on the bucket.** The bucket is versioned, so a normal destroy would fail on the leftover object
  versions. This setting lets `terraform destroy` delete every version and leave nothing billable behind. For production data I
  would set it to `false` (and add `prevent_destroy`) so that a mistaken destroy cannot wipe the data lake.
- **No `logs:CreateLogGroup` permission.** Terraform owns the log group, including its retention. The function can only write
  streams into it, so a late invocation cannot recreate an unmanaged log group after `destroy`.
- **Unqualified trigger.** As in `deploy.sh`, S3 invokes `$LATEST`. `publish = true` still records every code change as an
  immutable version. The next step would be an alias (`live`) with the trigger pointing at it, so that a rollback is one alias update.
- **State.** Local state (`terraform.tfstate`, git-ignored) is the simplest choice for one person deploying from CloudShell
  and destroying the same day. **Switch to the S3 backend** (commented in `versions.tf`: versioned bucket, `use_lockfile = true`
  or a DynamoDB lock table) as soon as a second person or CI runs `apply`. Otherwise two applies can corrupt state, or CI
  would not see existing resources. `.github/workflows/deploy.yml` refuses to run until the backend is enabled.
- **Reserved concurrency.** `5` caps cost and blast radius. Accounts whose total concurrency limit is 10 (common for new accounts)
  cannot reserve any capacity and fail with *"decreases account's UnreservedConcurrentExecution below its minimum value"*. In that
  case set `reserved_concurrency = -1` in `terraform.tfvars`.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `BucketAlreadyOwnedByYou`, `EntityAlreadyExists`, `ResourceConflictException` | The bash deployment is still up. Run `make teardown` first (same resource names), then `make tf-apply`. |
| `UnreservedConcurrentExecution below its minimum value` | Set `reserved_concurrency = -1` (see above). |
| No alarm emails | Click the confirmation link AWS sent to `alert_email`. The subscription shows "PendingConfirmation" until then. |
| `explicit deny in a service control policy` on every regional call | The account (new sign-up flow, AWS Builder ID) is pinned to its project home region. Probe it read-only with `aws lambda list-functions --region <r>` and set `region` in `terraform.tfvars` (the live run used `ap-southeast-2`). |
| The first `make tf-test` right after `apply` gets no output | S3 can take about a minute to start delivering events to a brand-new notification. Run `make tf-test` again (this happened in the live run). |
| `make tf-test` waits 90 s and fails | `aws logs tail /aws/lambda/recobee-raw-processor --since 10m`. The usual cause is a missing trigger (check the bucket's *Event notifications*). |
