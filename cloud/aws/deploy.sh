#!/usr/bin/env bash
# Deploys the real AWS slice: S3 (raw/) -> Lambda -> S3 (processed/, rejects/), with CloudWatch logs and an SQS DLQ.
# No-Terraform fallback: the primary path is infra/terraform (make tf-apply), which also adds alarms + SNS.
# Requirements: AWS CLI v2 configured (`aws configure`) with an admin/power user in YOUR account, zip, python3.
# Cost: all services used are inside the AWS free tier for this volume (a few invocations, < 1 MB of data).
# Usage:  ./deploy.sh                (region defaults to ap-south-1 / Mumbai)
#         AWS_REGION=us-east-1 ALERT_EMAIL=you@example.com ./deploy.sh
set -euo pipefail
cd "$(dirname "$0")"

REGION="${AWS_REGION:-ap-south-1}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
FUNCTION="recobee-raw-processor"
BUCKET="${BUCKET:-recobee-movie-intel-${ACCOUNT}-${REGION}}"
ROLE="${FUNCTION}-role"
export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION"
echo "== account $ACCOUNT  region $REGION  bucket $BUCKET"

# ---------- 1. S3 bucket: private, encrypted, versioned, lifecycle for old versions
if ! aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  if [ "$REGION" = "us-east-1" ]; then aws s3api create-bucket --bucket "$BUCKET" >/dev/null
  else aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration LocationConstraint="$REGION" >/dev/null; fi
fi
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled
aws s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" --lifecycle-configuration \
  '{"Rules":[{"ID":"expire-old-versions","Status":"Enabled","Filter":{"Prefix":""},"NoncurrentVersionExpiration":{"NoncurrentDays":30}}]}'
aws s3api put-bucket-tagging --bucket "$BUCKET" --tagging 'TagSet=[{Key=project,Value=recobee-assignment}]'
echo "== bucket ready (private, SSE-S3, versioned)"

# ---------- 2. Dead-letter queue + log group with retention
aws sqs create-queue --queue-name "${FUNCTION}-dlq" --attributes MessageRetentionPeriod=1209600 >/dev/null
DLQ_ARN="arn:aws:sqs:${REGION}:${ACCOUNT}:${FUNCTION}-dlq"
aws logs create-log-group --log-group-name "/aws/lambda/${FUNCTION}" 2>/dev/null || true
aws logs put-retention-policy --log-group-name "/aws/lambda/${FUNCTION}" --retention-in-days 14

# ---------- 3. Least-privilege IAM role (only this bucket's prefixes, this log group, this DLQ)
sed -e "s/__BUCKET__/${BUCKET}/g" -e "s/__REGION__/${REGION}/g" -e "s/__ACCOUNT__/${ACCOUNT}/g" -e "s/__FUNCTION__/${FUNCTION}/g" \
  iam/lambda-policy.template.json > /tmp/recobee-lambda-policy.json
if ! aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  aws iam create-role --role-name "$ROLE" --assume-role-policy-document file://iam/trust-policy.json \
    --tags Key=project,Value=recobee-assignment >/dev/null
  echo "== waiting for IAM role to propagate"; sleep 12
fi
aws iam put-role-policy --role-name "$ROLE" --policy-name "${FUNCTION}-least-privilege" --policy-document file:///tmp/recobee-lambda-policy.json
ROLE_ARN="$(aws iam get-role --role-name "$ROLE" --query Role.Arn --output text)"

# ---------- 4. Package + create/update the function
rm -f /tmp/recobee-lambda.zip && (cd lambda_processor && zip -q /tmp/recobee-lambda.zip handler.py buzz_reference.json)
ENVV="Variables={OUTPUT_PREFIX=processed/,REJECT_PREFIX=rejects/,HIT_ROI=2.0}"
if aws lambda get-function --function-name "$FUNCTION" >/dev/null 2>&1; then
  aws lambda update-function-code --function-name "$FUNCTION" --zip-file fileb:///tmp/recobee-lambda.zip >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION"
  aws lambda update-function-configuration --function-name "$FUNCTION" --environment "$ENVV" >/dev/null
else
  for i in 1 2 3 4; do  # retry while the new role propagates
    aws lambda create-function --function-name "$FUNCTION" --runtime python3.12 --architectures arm64 \
      --handler handler.lambda_handler --role "$ROLE_ARN" --zip-file fileb:///tmp/recobee-lambda.zip \
      --timeout 60 --memory-size 256 --environment "$ENVV" --dead-letter-config TargetArn="$DLQ_ARN" \
      --tags project=recobee-assignment >/dev/null && break || { echo "retrying create-function ($i)"; sleep 10; }
  done
fi
aws lambda wait function-active-v2 --function-name "$FUNCTION"
VERSION="$(aws lambda publish-version --function-name "$FUNCTION" --description "deploy $(date -u +%FT%TZ)" --query Version --output text)"
aws lambda put-function-event-invoke-config --function-name "$FUNCTION" --maximum-retry-attempts 2 --maximum-event-age-in-seconds 3600 >/dev/null
# Concurrency cap = cost/blast-radius guard (skipped if the account's unreserved concurrency is too low)
aws lambda put-function-concurrency --function-name "$FUNCTION" --reserved-concurrent-executions 5 >/dev/null 2>&1 \
  || echo "   (note: reserved concurrency not set - account limit too low; fine for the demo)"
echo "== function ready, published version $VERSION"

# ---------- 5. Allow S3 to invoke + wire the bucket notification (raw/*.csv only)
aws lambda add-permission --function-name "$FUNCTION" --statement-id s3-invoke --action lambda:InvokeFunction \
  --principal s3.amazonaws.com --source-arn "arn:aws:s3:::${BUCKET}" --source-account "$ACCOUNT" >/dev/null 2>&1 || true
FN_ARN="$(aws lambda get-function --function-name "$FUNCTION" --query Configuration.FunctionArn --output text)"
aws s3api put-bucket-notification-configuration --bucket "$BUCKET" --notification-configuration "{
  \"LambdaFunctionConfigurations\": [{\"Id\": \"raw-csv-to-processor\", \"LambdaFunctionArn\": \"${FN_ARN}\",
    \"Events\": [\"s3:ObjectCreated:*\"],
    \"Filter\": {\"Key\": {\"FilterRules\": [{\"Name\": \"prefix\", \"Value\": \"raw/\"}, {\"Name\": \"suffix\", \"Value\": \".csv\"}]}}}]}"

# ---------- 6. Optional budget alert (email) - set ALERT_EMAIL to enable
if [ -n "${ALERT_EMAIL:-}" ]; then
  aws budgets create-budget --account-id "$ACCOUNT" \
    --budget '{"BudgetName":"recobee-assignment-5usd","BudgetLimit":{"Amount":"5","Unit":"USD"},"TimeUnit":"MONTHLY","BudgetType":"COST"}' \
    --notifications-with-subscribers "[{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":20,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"${ALERT_EMAIL}\"}]}]" \
    2>/dev/null && echo "== budget alert created (USD 5/month, email at 20%)" || echo "   (budget already exists or not permitted)"
fi

# ---------- 7. End-to-end run (shared with the Terraform path: make tf-test)
bash ./smoke_test.sh "$BUCKET" "$FUNCTION"
echo "== DONE. Take console screenshots now (docs/DEPLOY_CHECKLIST.md), then run ./teardown.sh"
