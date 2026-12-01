# Deployment evidence: live AWS run, 1 Dec 2026 (ap-southeast-2)

Every file here was written by `make tf-apply` and `make tf-test` (`cloud/aws/smoke_test.sh`) against the real deployment, except
`lambda_logs_after_reinvoke.txt`, a read-only `aws logs tail` taken right after the run (see below). Nothing was edited, except that the
12-digit AWS account ID is replaced with `<account-id>` before publishing.

**Region.** The account was created through the new AWS sign-up flow, so an AWS-managed service control policy pins it to its project home
region, Sydney (`ap-southeast-2`); every other region returns "explicit deny in a service control policy". The design default is
`ap-south-1`; `region` is a Terraform variable.

**Reserved concurrency.** The account's total Lambda concurrency limit is 5, and AWS keeps all 5 unreserved, so this deployment runs with
`reserved_concurrency = -1` (the first apply failed on `PutFunctionConcurrency` exactly as `infra/terraform/README.md` describes).

Console screenshots of the same run are in [`docs/screenshots/`](../../../docs/screenshots/) (`aws_01` S3 output, `aws_02` Lambda and its
S3 trigger, `aws_03` CloudWatch log group, `aws_04` IAM role with the least-privilege inline policy, `aws_05` Terraform apply and state).

| File | What it shows |
|---|---|
| `terraform_apply.txt` | The second, successful apply: `Resources: 5 added, 0 changed, 1 destroyed`, published Lambda version 2. The first apply (not saved: `tee` overwrites) created the other 13 resources and then stopped on the reserved-concurrency error, leaving the function marked tainted; the second apply, with `-1`, replaced it and added the trigger, the permission, the retry config and the Errors alarm. |
| `terraform_state_list.txt` | The 18 managed resources after the successful apply |
| `terraform_outputs.txt` | Bucket, function, DLQ, log group, SNS topic, region |
| `RUN_LOG.txt` | The three smoke-test runs. Run 1 came before the trigger existed. Run 2 uploaded ~20 s after the trigger was created, before S3 started delivering events. Run 3 passed. |
| `processed_output.json` | The Lambda output for run 3: lineage metadata (input key, `VersionId`, ETag, time, processor version), 42 rows in, 41 out, 3 rejects, `buzz_scale: reference`, and the records |
| `rejects.jsonl` | The 3 row-level rejection reasons (missing title, malformed numbers, negative views) |
| `s3_listing.txt` | `raw/`, `processed/` and `rejects/` objects in the bucket |
| `lambda_logs.txt` | CloudWatch log of the triggered invocation: cold start, JSON `processed` line, duration ~3.1 s, 95 MB used |
| `reinvoke_event.json`, `reinvoke_response.json` | The same S3 event re-sent by hand: the function returns `"status": "skipped"` (idempotent by input `VersionId`) |
| `lambda_logs_after_reinvoke.txt` | Both log lines: `processed` and `already processed, skipping (idempotent)` |
