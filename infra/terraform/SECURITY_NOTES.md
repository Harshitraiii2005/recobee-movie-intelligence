# Security notes for the Terraform slice

Scanned with `checkov -d infra/terraform` (checkov 3.4.14): **56 passed, 0 failed, 10 skipped**. `tflint` with the AWS ruleset
reports no findings. Each skipped check is listed below with the reason; the same reason is written inline as a
`#checkov:skip=` comment on the resource, so the scan output is self-explaining. The theme is the same throughout: **free-tier
demo, public film statistics, no secrets in the data path**. Every control that is free is switched on.

## What is on

| Control | Where |
|---|---|
| Least-privilege IAM: one role, prefix-scoped S3 actions, its own log group and DLQ only, no `*` resources | `iam.tf` |
| S3 public access block (all four), SSE-S3 encryption, versioning, lifecycle expiry of old versions | `s3.tf` |
| SQS DLQ encrypted with SSE-SQS (free) | `lambda.tf` |
| S3 may invoke the Lambda only from this bucket **and** this account (`source_account`, confused-deputy protection) | `lambda.tf` |
| Reserved concurrency (blast-radius and cost cap), 60 s timeout | `lambda.tf` |
| Alarms on errors and DLQ depth, USD 5 budget | `monitoring.tf` |
| No secrets in code, state or variables; `*.tfvars`, `*.tfstate*` and `.terraform/` are git-ignored | `.gitignore` |

## Accepted findings

| Check | Resource | Why it is accepted here | What production would do |
|---|---|---|---|
| CKV_AWS_18 S3 access logging | bucket | Needs a second log bucket plus storage cost. CloudTrail management events already record who changed the bucket. | Server access logs or CloudTrail data events to a central log bucket. |
| CKV_AWS_144 cross-region replication | bucket | Doubles storage cost. The data is re-creatable from the public sources. | CRR for the raw zone only, if RPO requires it. |
| CKV_AWS_145 KMS encryption (S3) | bucket | SSE-S3 already encrypts at rest. A customer-managed key costs USD 1/month plus requests, and this is the "no CMK" cost rule. | SSE-KMS with a CMK when data is proprietary, for key-level access control and audit. |
| CKV_AWS_158 KMS encryption (logs) | log group | Same cost rule. CloudWatch encrypts logs with a service key. The logs hold counts and keys, no personal data. | CMK if logs ever contain user data. |
| CKV_AWS_338 log retention ≥ 1 year | log group | 14 days is a deliberate cost choice for a demo (configurable through `log_retention_days`). | 365 days or export to S3/Glacier. |
| CKV_AWS_26 SNS encryption | `recobee-alerts` | CloudWatch alarms cannot publish to a topic encrypted with the AWS-managed `aws/sns` key, and a CMK costs money. Alarm messages contain no sensitive data. | CMK with a key policy that allows `cloudwatch.amazonaws.com`. |
| CKV_AWS_117 Lambda in a VPC | function | The function only calls S3, SQS and CloudWatch. A VPC would need a NAT gateway (about USD 32/month) or VPC endpoints, which the free-tier rule excludes. | VPC plus gateway endpoints only if the function had to reach private resources (for example a VPC-peered MongoDB). |
| CKV_AWS_173 env-var encryption with a CMK | function | Env vars are prefixes and a threshold, not secrets. The default AWS-managed encryption applies. | Secrets would go in Secrets Manager, read at cold start, and never in env vars. |
| CKV_AWS_272 code signing | function | Needs AWS Signer profiles and a signing step in CI; out of scope for a single-author demo. Terraform tracks the zip hash. | Signer profile plus `code_signing_config` enforced, with signing in the deploy pipeline. |
| CKV_AWS_50 X-Ray tracing | function | X-Ray's `PutTraceSegments` only supports `Resource: "*"`, which conflicts with the no-wildcard IAM rule. One structured JSON log line per event (duration, rows, rejects, versions) covers tracing for a single function. | Enable it once the workflow spans several services (Step Functions → Lambda → SageMaker). |

## Also considered

- **TLS-only bucket policy** (`aws:SecureTransport = false` → Deny). It is free and a sensible hardening step, but `deploy.sh` does
  not set it and the slice must match the bash path, so it is listed here as the first addition for production.
- **GitHub Actions** pin actions to major tags for readability. A production repository would pin to commit SHAs and use
  Dependabot to bump them.
- **CI deploy role** (`github_oidc.tf.example`): OIDC trust limited to one repository and the `main` branch, no long-lived keys,
  and resources scoped to `recobee-*` names. The policy is wider than the Lambda role because it has to create IAM, Lambda,
  S3 and so on. That is the reason it is opt-in and not applied by default.
