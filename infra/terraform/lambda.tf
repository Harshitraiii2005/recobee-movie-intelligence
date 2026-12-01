# The processor Lambda and its failure path: S3 raw/*.csv event -> Lambda (2 async retries, max event age
# 1 h) -> SQS dead-letter queue. Same code, limits and settings as cloud/aws/deploy.sh. The zip holds exactly
# two files: handler.py (stdlib only) and buzz_reference.json (written by `python -m src.pipeline`).

locals {
  lambda_src = "${path.module}/../../cloud/aws/lambda_processor"
}

data "archive_file" "lambda" {
  type        = "zip"
  output_path = "${path.module}/build/lambda.zip"

  source {
    content  = file("${local.lambda_src}/handler.py")
    filename = "handler.py"
  }

  source {
    content  = file("${local.lambda_src}/buzz_reference.json")
    filename = "buzz_reference.json"
  }
}

resource "aws_sqs_queue" "dlq" {
  name                      = "${local.function_name}-dlq"
  message_retention_seconds = 1209600 # 14 days to inspect and replay failed events
  sqs_managed_sse_enabled   = true    # SSE-SQS: free encryption at rest
}

resource "aws_cloudwatch_log_group" "lambda" {
  #checkov:skip=CKV_AWS_158:Logs are encrypted with the CloudWatch service key; a customer-managed KMS key costs USD 1/month.
  #checkov:skip=CKV_AWS_338:14-day retention is a deliberate cost choice for a demo; production would keep 1 year.
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "processor" {
  #checkov:skip=CKV_AWS_117:No VPC: the function only talks to S3/SQS/CloudWatch, and a VPC would need a NAT gateway or endpoints (cost).
  #checkov:skip=CKV_AWS_173:Environment variables hold only prefixes and a threshold, no secrets; default AWS-managed encryption applies.
  #checkov:skip=CKV_AWS_272:Code signing needs AWS Signer profiles; out of scope for a single-author demo (zip hash is tracked by Terraform).
  #checkov:skip=CKV_AWS_50:X-Ray needs xray:PutTraceSegments on Resource "*", which conflicts with the no-wildcard policy; structured logs cover tracing here.
  function_name = local.function_name
  description   = "S3 raw/*.csv -> validate + features -> processed/ and rejects/ (Terraform)"
  role          = aws_iam_role.lambda.arn
  runtime       = "python3.12"
  architectures = ["arm64"] # Graviton: cheaper per GB-second
  handler       = "handler.lambda_handler"

  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  publish          = true # every code change publishes an immutable, numbered version

  memory_size                    = 256
  timeout                        = 60
  reserved_concurrent_executions = var.reserved_concurrency

  environment {
    variables = {
      OUTPUT_PREFIX = "processed/"
      REJECT_PREFIX = "rejects/"
      HIT_ROI       = "2.0"
    }
  }

  dead_letter_config {
    target_arn = aws_sqs_queue.dlq.arn
  }

  # Lambda checks at create time that the role may send to the DLQ, so the policy must exist first.
  depends_on = [aws_iam_role_policy.lambda, aws_cloudwatch_log_group.lambda]
}

resource "aws_lambda_function_event_invoke_config" "processor" {
  function_name                = aws_lambda_function.processor.function_name
  maximum_retry_attempts       = 2
  maximum_event_age_in_seconds = 3600
}

# Allow S3 (only this bucket, only from this account) to invoke the function.
resource "aws_lambda_permission" "s3_invoke" {
  statement_id   = "s3-invoke"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.processor.function_name
  principal      = "s3.amazonaws.com"
  source_arn     = aws_s3_bucket.data.arn
  source_account = local.account_id
}

resource "aws_s3_bucket_notification" "raw_csv" {
  bucket = aws_s3_bucket.data.id

  lambda_function {
    id                  = "raw-csv-to-processor"
    lambda_function_arn = aws_lambda_function.processor.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "raw/"
    filter_suffix       = ".csv"
  }

  # S3 validates the destination when the notification is saved, so the permission must exist first.
  depends_on = [aws_lambda_permission.s3_invoke]
}
