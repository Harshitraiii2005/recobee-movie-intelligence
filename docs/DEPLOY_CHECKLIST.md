# Deploy checklist: AWS CloudShell, ap-south-1 (about 20 minutes, expected cost USD 0.00)

Follow this top to bottom to deploy the Terraform slice, collect the evidence the brief asks for, and delete everything.
Each step says what you should see. If you see something else, stop and check the Troubleshooting table in
[`infra/terraform/README.md`](../infra/terraform/README.md).

## 0. Before you start

- [ ] Sign in to the AWS console with an admin user in **your** account. Set the region selector (top right) to
      **Asia Pacific (Mumbai) ap-south-1**, then open **CloudShell** (the `>_` icon).
- [ ] **No leftovers from the bash path.** The Terraform resources use the same names as `deploy.sh`. Run:
      ```bash
      aws lambda get-function --function-name recobee-raw-processor --query Configuration.FunctionName
      ```
      Expected: `ResourceNotFoundException`. If it prints the name, run `bash cloud/aws/teardown.sh` after step 2, then continue.
- [ ] On your laptop, have `recobee-movie-intelligence-HarshitRai.zip` ready (built in the folder above the repository).

> **"Unable to create the environment. Your account verification is in progress."** New AWS accounts are held until AWS
> finishes verifying them (it says up to 2 days, but it is often done within hours). Until then most services refuse requests, not
> just CloudShell. Check your email (including spam) for any AWS request for card or identity details. If it takes long, open a free case:
> Support Center → *Create case* → *Account and billing* → *Account* → *Activation*. Delete the failed environment (*Actions → Delete*)
> before retrying. Once verified, you can also skip CloudShell and run the same `make tf-*` targets from your laptop:
> `brew install awscli`, then `aws configure` with an access key for an **IAM user** (not the root user), region `ap-south-1`.

## 1. Upload the project and install Terraform (once; both persist in CloudShell's home directory)

- [ ] CloudShell → **Actions → Upload file** → choose the zip.
```bash
cd ~ && unzip -q -o recobee-movie-intelligence-HarshitRai.zip && cd recobee-movie-intelligence

TF_VERSION=1.17.2                                   # same version used to validate and test this code
ARCH=$(uname -m | sed 's/x86_64/amd64/; s/aarch64/arm64/')
curl -fsSLo /tmp/terraform.zip "https://releases.hashicorp.com/terraform/${TF_VERSION}/terraform_${TF_VERSION}_linux_${ARCH}.zip"
mkdir -p ~/bin && unzip -o -q /tmp/terraform.zip -d ~/bin && export PATH="$HOME/bin:$PATH"
terraform version                                   # expect: Terraform v1.17.2
command -v make zip >/dev/null || sudo dnf install -y make zip
aws sts get-caller-identity --query Account --output text   # your account id, confirms credentials
```

## 2. Configure

```bash
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars
nano infra/terraform/terraform.tfvars        # set alert_email = "<your email>", keep enable_budget = true
```

## 3. Deploy

```bash
make tf-init      # expect "Terraform has been successfully initialized!"
make tf-plan      # expect "Plan: 18 to add, 0 to change, 0 to destroy." (16 without alert_email + budget)
make tf-apply     # applies the reviewed plan; expect "Apply complete! Resources: 18 added"
```
`make tf-apply` also saves the output to `cloud/aws/evidence/terraform_apply.txt`.

- [ ] **Click the confirmation link** in the email from *AWS Notifications* ("AWS Notification - Subscription Confirmation").
      Without it, alarms send nothing. Check it worked:
      ```bash
      aws sns list-subscriptions-by-topic --topic-arn "$(terraform -chdir=infra/terraform output -raw alerts_topic_arn)" \
        --query 'Subscriptions[].SubscriptionArn'    # an ARN, not "PendingConfirmation"
      ```

## 4. Test the slice (this produces the evidence)

```bash
make tf-test            # ~30 s. Expect the output metadata, the logs, then "== PASS: S3 -> Lambda -> S3 works ..."
make tf-test-failure    # optional, ~4 min. Expect "== DLQ has 1 message(s)" and "== PASS: failure went Lambda -> 2 retries -> DLQ"
```
`cloud/aws/evidence/` now contains `terraform_apply.txt`, `terraform_state_list.txt`, `terraform_outputs.txt`,
`processed_output.json`, `rejects.jsonl`, `s3_listing.txt`, `lambda_logs.txt`, `reinvoke_event.json`,
`reinvoke_response.json` and `RUN_LOG.txt` (plus `dlq_message.json`, `failure_logs.txt` and `alarm_state.txt` after the
failure test). These files contain your account ID inside the bucket name. That is not a secret, but redact it if you prefer.

## 5. Take 5 screenshots (save them in the repository as `docs/screenshots/aws_0N_*.png`)

| # | File name | Where in the console | What must be visible |
|---|---|---|---|
| 1 | `aws_01_s3_output.png` | S3 → `recobee-movie-intel-<account>-ap-south-1` → `processed/csm/` | the `csm_sample_40_<time>__<version>.json` object (also open `rejects/csm/` if it fits) |
| 2 | `aws_02_lambda_trigger.png` | Lambda → `recobee-raw-processor` → *Configuration → Triggers* | the S3 trigger with prefix `raw/` and suffix `.csv` (the function overview diagram with the S3 trigger also works) |
| 3 | `aws_03_cloudwatch_logs.png` | CloudWatch → Log groups → `/aws/lambda/recobee-raw-processor` → newest stream | the JSON lines `"msg": "processed"` and `"already processed, skipping (idempotent)"` |
| 4 | `aws_04_iam_policy.png` | IAM → Roles → `recobee-raw-processor-role` → *Permissions* → `recobee-raw-processor-least-privilege` → JSON | the prefix-scoped statements (no `"Resource": "*"`) |
| 5 | `aws_05_terraform.png` | the CloudShell tab | `Apply complete! Resources: 18 added` and the `make tf-test` PASS line (or `terraform state list`) |

Optional extras: `aws_06_alarm_email.png` (the ALARM email after `make tf-test-failure`) and `aws_07_budget.png` (Billing → Budgets).

## 6. Bring the evidence home

```bash
cd ~/recobee-movie-intelligence && zip -r ~/evidence.zip cloud/aws/evidence
```
CloudShell → **Actions → Download file** → `/home/cloudshell-user/evidence.zip`. On your laptop, unzip it into the repository so the
files land in `cloud/aws/evidence/`.

## 7. Destroy everything and prove it

```bash
cd ~/recobee-movie-intelligence
make tf-destroy     # type "yes"; expect "Destroy complete! Resources: 18 destroyed."
terraform -chdir=infra/terraform state list          # expect no output
```
Then run this block. It saves the proof to `cloud/aws/evidence/teardown_check.txt`:
```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
export AWS_REGION=$(aws configure get region)   # the region you deployed to (your account's home region)
{
  echo "== tagged resources left in $AWS_REGION (expect [])"
  aws resourcegroupstaggingapi get-resources --tag-filters Key=project,Values=recobee-assignment \
    --query 'ResourceTagMappingList[].ResourceARN'
  echo "== per-service checks (each should report not found / empty)"
  aws s3api head-bucket --bucket "recobee-movie-intel-${ACCOUNT}-${AWS_REGION}" 2>&1 | tail -1
  aws lambda get-function --function-name recobee-raw-processor 2>&1 | tail -1
  aws iam get-role --role-name recobee-raw-processor-role 2>&1 | tail -1
  aws sqs get-queue-url --queue-name recobee-raw-processor-dlq 2>&1 | tail -1
  aws logs describe-log-groups --log-group-name-prefix /aws/lambda/recobee --query 'logGroups[].logGroupName'
  aws sns list-topics --query "Topics[?contains(TopicArn, 'recobee')]"
  aws cloudwatch describe-alarms --alarm-name-prefix recobee --query 'MetricAlarms[].AlarmName'
  aws budgets describe-budgets --account-id "$ACCOUNT" --query "Budgets[?BudgetName=='recobee-assignment-5usd'].BudgetName" 2>&1
} | tee cloud/aws/evidence/teardown_check.txt
```
Why the per-service checks too: the tagging API is regional and does not list IAM roles or budgets, and it can show a
just-deleted resource for a few minutes. If it is not `[]`, wait 10 minutes and run the block again. Download the updated
evidence (step 6) once more.

- [ ] After 24 hours: Billing → Bills → this month shows **USD 0.00** for S3, Lambda, SQS, SNS and CloudWatch.
- [ ] If you deployed from your laptop: delete the access key (IAM → Users → `recobee-deployer` → *Security credentials* →
      *Actions → Delete*) and the user, then run `rm ~/.aws/credentials` on the laptop. Long-lived keys should not outlive the demo.

## 8. Update the docs with what actually happened

- [ ] `README.md` §9: replace the **Deployment status** line with the date and "deployed, tested and destroyed; evidence in
      `cloud/aws/evidence/`, screenshots `docs/screenshots/aws_*.png`".
- [ ] `docs/REQUIREMENTS_TRACEABILITY.md`: change the rows marked *(pending your run)* from ⚠️ to ✅.
- [ ] Rebuild the zip (README §1 has the command) so that it includes the evidence and screenshots.
