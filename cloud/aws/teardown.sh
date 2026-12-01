#!/usr/bin/env bash
# Removes everything deploy.sh created (bucket incl. all object versions, Lambda, role, DLQ, logs, budget).
set -euo pipefail
REGION="${AWS_REGION:-ap-south-1}"; export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
FUNCTION="recobee-raw-processor"; BUCKET="${BUCKET:-recobee-movie-intel-${ACCOUNT}-${REGION}}"; ROLE="${FUNCTION}-role"
read -r -p "Delete bucket $BUCKET, function $FUNCTION and related resources? [y/N] " ok; [ "$ok" = "y" ] || exit 1

if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  aws s3api put-bucket-notification-configuration --bucket "$BUCKET" --notification-configuration '{}'
  python3 - "$BUCKET" <<'PY'
import json, subprocess, sys
b = sys.argv[1]
while True:
    out = json.loads(subprocess.check_output(["aws", "s3api", "list-object-versions", "--bucket", b, "--max-items", "500", "--output", "json"]) or b"{}")
    objs = [{"Key": o["Key"], "VersionId": o["VersionId"]} for o in out.get("Versions", []) + out.get("DeleteMarkers", [])]
    if not objs: break
    subprocess.check_call(["aws", "s3api", "delete-objects", "--bucket", b, "--delete", json.dumps({"Objects": objs, "Quiet": True})])
PY
  aws s3api delete-bucket --bucket "$BUCKET" && echo "deleted bucket"
fi
aws lambda delete-function --function-name "$FUNCTION" 2>/dev/null && echo "deleted function" || true
aws iam delete-role-policy --role-name "$ROLE" --policy-name "${FUNCTION}-least-privilege" 2>/dev/null || true
aws iam delete-role --role-name "$ROLE" 2>/dev/null && echo "deleted role" || true
Q="$(aws sqs get-queue-url --queue-name "${FUNCTION}-dlq" --query QueueUrl --output text 2>/dev/null || true)"
[ -n "$Q" ] && aws sqs delete-queue --queue-url "$Q" && echo "deleted DLQ" || true
aws logs delete-log-group --log-group-name "/aws/lambda/${FUNCTION}" 2>/dev/null && echo "deleted log group" || true
aws budgets delete-budget --account-id "$ACCOUNT" --budget-name recobee-assignment-5usd 2>/dev/null && echo "deleted budget" || true
echo "Teardown complete. Check Billing > Bills after 24h to confirm USD 0.00."
