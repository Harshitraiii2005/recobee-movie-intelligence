#!/usr/bin/env bash
# End-to-end check of the deployed slice, shared by deploy.sh (bash path) and `make tf-test` (Terraform path).
# Happy path: upload the sample CSV to raw/, wait for the Lambda output in processed/, then save the output,
# the rejects log, the S3 listing, the Lambda logs and an idempotent re-invoke to cloud/aws/evidence/.
# Failure path (--failure): upload a CSV with a broken schema -> Lambda fails -> 2 async retries -> SQS DLQ -> alarms.
# Usage:  smoke_test.sh <bucket> <function>              (about 30 s)
#         smoke_test.sh --failure <bucket> <function>    (about 3-5 min, waits for the retries)
set -euo pipefail
cd "$(dirname "$0")"

MODE=happy
if [ "${1:-}" = "--failure" ]; then MODE=failure; shift; fi
BUCKET="${1:?usage: smoke_test.sh [--failure] <bucket> <function>}"
FUNCTION="${2:?usage: smoke_test.sh [--failure] <bucket> <function>}"
export AWS_REGION="${AWS_REGION:-ap-south-1}"
export AWS_DEFAULT_REGION="$AWS_REGION"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p evidence
echo "run $MODE at $TS  bucket=$BUCKET  function=$FUNCTION  region=$AWS_REGION" | tee -a evidence/RUN_LOG.txt

if [ "$MODE" = happy ]; then
  STEM="csm_sample_40_${TS}"
  KEY="raw/csm/${STEM}.csv"
  aws s3 cp sample_data/csm_sample_40.csv "s3://${BUCKET}/${KEY}" >/dev/null
  echo "== uploaded s3://${BUCKET}/${KEY}; waiting for the Lambda output..."
  OUT=""
  for _ in $(seq 1 30); do
    OUT="$(aws s3api list-objects-v2 --bucket "$BUCKET" --prefix "processed/csm/${STEM}__" --query 'Contents[0].Key' --output text)"
    if [ -n "$OUT" ] && [ "$OUT" != "None" ]; then break; fi
    OUT=""; sleep 3
  done
  [ -n "$OUT" ] || { echo "FAIL: no output after 90 s. Check: aws logs tail /aws/lambda/${FUNCTION} --since 10m"; exit 1; }
  REJ="rejects/${OUT#processed/}"; REJ="${REJ%.json}.jsonl"
  echo "== output:  s3://${BUCKET}/${OUT}"
  echo "== rejects: s3://${BUCKET}/${REJ}"
  aws s3 cp "s3://${BUCKET}/${OUT}" evidence/processed_output.json >/dev/null
  aws s3 cp "s3://${BUCKET}/${REJ}" evidence/rejects.jsonl >/dev/null
  python3 -c "import json;d=json.load(open('evidence/processed_output.json'));print(json.dumps(d['meta'],indent=1));print('first record:',json.dumps(d['records'][0])[:400])"
  aws s3 ls "s3://${BUCKET}" --recursive | tee evidence/s3_listing.txt

  echo "== idempotency: re-invoking with the same S3 event must log 'already processed' and return 'skipped'"
  VID="$(aws s3api head-object --bucket "$BUCKET" --key "$KEY" --query VersionId --output text)"
  printf '{"Records":[{"s3":{"bucket":{"name":"%s"},"object":{"key":"%s","versionId":"%s"}}}]}' "$BUCKET" "$KEY" "$VID" > evidence/reinvoke_event.json
  aws lambda invoke --function-name "$FUNCTION" --cli-binary-format raw-in-base64-out \
    --payload file://evidence/reinvoke_event.json evidence/reinvoke_response.json >/dev/null
  cat evidence/reinvoke_response.json; echo
  grep -q '"skipped"' evidence/reinvoke_response.json || { echo "FAIL: re-invoke was not skipped"; exit 1; }

  echo "== Lambda logs (both the 'processed' and the 'already processed, skipping' lines)"
  sleep 5  # CloudWatch Logs ingestion lag
  aws logs tail "/aws/lambda/${FUNCTION}" --since 10m --format short | tee evidence/lambda_logs.txt
  echo "== PASS: S3 -> Lambda -> S3 works and re-delivery is a no-op. Evidence in cloud/aws/evidence/"
  exit 0
fi

# ---------- failure path: a CSV without the required 'Movie' column makes the handler raise
KEY="raw/csm/broken_schema_${TS}.csv"
printf 'Title,Year\nNo Movie Column,2015\n' | aws s3 cp - "s3://${BUCKET}/${KEY}"
DLQ_URL="$(aws sqs get-queue-url --queue-name "${FUNCTION}-dlq" --query QueueUrl --output text)"
echo "== uploaded s3://${BUCKET}/${KEY}; Lambda fails, retries twice (~1 and ~2 min later), then sends the event to the DLQ"
N=0
for _ in $(seq 1 48); do  # up to 8 minutes
  N="$(aws sqs get-queue-attributes --queue-url "$DLQ_URL" --attribute-names ApproximateNumberOfMessages \
        --query Attributes.ApproximateNumberOfMessages --output text)"
  if [ "$N" != "0" ]; then break; fi
  sleep 10
done
[ "$N" != "0" ] || { echo "FAIL: nothing reached the DLQ after 8 minutes"; exit 1; }
echo "== DLQ has $N message(s)"
# --visibility-timeout 0 peeks without hiding the message, so the DLQ alarm still sees it
aws sqs receive-message --queue-url "$DLQ_URL" --attribute-names All --message-attribute-names All \
  --visibility-timeout 0 | tee evidence/dlq_message.json
aws logs filter-log-events --log-group-name "/aws/lambda/${FUNCTION}" --filter-pattern '"processing failed"' \
  --start-time "$(( ($(date +%s) - 900) * 1000 ))" --query 'events[].message' --output text | tee evidence/failure_logs.txt
aws cloudwatch describe-alarms --alarm-name-prefix "$FUNCTION" --query 'MetricAlarms[].[AlarmName,StateValue]' \
  --output text | tee evidence/alarm_state.txt
echo "== PASS: failure went Lambda -> 2 retries -> DLQ. Alarms move to ALARM within ~5 min (email if alert_email is confirmed)."
