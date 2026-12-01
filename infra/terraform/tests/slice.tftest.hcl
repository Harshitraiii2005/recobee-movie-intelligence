# Plan-only tests against a mocked AWS provider: no credentials, no AWS calls, no cost (`terraform test`).
# They pin the slice to the settings cloud/aws/deploy.sh uses, so the Terraform and bash paths cannot drift,
# and check the optional alert/budget switches. Real behaviour is proven by `make tf-test` after apply.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{}" }
  }
}

run "slice_matches_deploy_sh" {
  command = plan

  assert {
    condition     = aws_s3_bucket.data.bucket == "recobee-movie-intel-123456789012-ap-south-1" && aws_s3_bucket.data.force_destroy
    error_message = "bucket name must follow deploy.sh and force_destroy must be on for a clean teardown"
  }
  assert {
    condition     = aws_s3_bucket_versioning.data.versioning_configuration[0].status == "Enabled"
    error_message = "bucket versioning must be enabled (data versioning + idempotency by VersionId)"
  }
  assert {
    condition     = aws_s3_bucket_lifecycle_configuration.data.rule[0].noncurrent_version_expiration[0].noncurrent_days == 30
    error_message = "noncurrent versions must expire after 30 days"
  }
  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.data.block_public_acls, aws_s3_bucket_public_access_block.data.block_public_policy,
      aws_s3_bucket_public_access_block.data.ignore_public_acls, aws_s3_bucket_public_access_block.data.restrict_public_buckets,
    ])
    error_message = "all four public-access blocks must be on"
  }
  assert {
    condition = (aws_lambda_function.processor.function_name == "recobee-raw-processor"
      && aws_lambda_function.processor.runtime == "python3.12"
      && aws_lambda_function.processor.architectures == tolist(["arm64"])
      && aws_lambda_function.processor.memory_size == 256 && aws_lambda_function.processor.timeout == 60
    && aws_lambda_function.processor.publish && aws_lambda_function.processor.reserved_concurrent_executions == 5)
    error_message = "Lambda settings must match deploy.sh"
  }
  assert {
    condition     = aws_lambda_function.processor.environment[0].variables == tomap({ OUTPUT_PREFIX = "processed/", REJECT_PREFIX = "rejects/", HIT_ROI = "2.0" })
    error_message = "Lambda environment must match deploy.sh"
  }
  assert {
    condition     = aws_lambda_function_event_invoke_config.processor.maximum_retry_attempts == 2 && aws_lambda_function_event_invoke_config.processor.maximum_event_age_in_seconds == 3600
    error_message = "async retries must be 2 with a 1-hour maximum event age"
  }
  assert {
    condition = (aws_s3_bucket_notification.raw_csv.lambda_function[0].filter_prefix == "raw/"
      && aws_s3_bucket_notification.raw_csv.lambda_function[0].filter_suffix == ".csv"
    && aws_s3_bucket_notification.raw_csv.lambda_function[0].events == toset(["s3:ObjectCreated:*"]))
    error_message = "trigger must fire only for raw/*.csv object creation"
  }
  assert {
    condition     = aws_lambda_permission.s3_invoke.principal == "s3.amazonaws.com" && aws_lambda_permission.s3_invoke.source_account == "123456789012"
    error_message = "only S3 from this account may invoke the function"
  }
  assert {
    condition     = aws_sqs_queue.dlq.message_retention_seconds == 1209600 && aws_cloudwatch_log_group.lambda.retention_in_days == 14
    error_message = "DLQ keeps 14 days, logs keep 14 days"
  }
  assert {
    condition     = length(aws_sns_topic_subscription.email) == 0 && length(aws_budgets_budget.monthly) == 0
    error_message = "with defaults there is no email subscription and no budget"
  }
}

run "alerts_and_budget_enabled" {
  command = plan

  variables {
    alert_email   = "alerts@example.com"
    enable_budget = true
  }

  assert {
    condition     = length(aws_sns_topic_subscription.email) == 1 && aws_sns_topic_subscription.email[0].protocol == "email"
    error_message = "alert_email must create one email subscription"
  }
  assert {
    condition     = length(aws_budgets_budget.monthly) == 1 && aws_budgets_budget.monthly[0].limit_amount == "5"
    error_message = "enable_budget must create the USD 5 budget"
  }
}

run "budget_without_email_is_rejected" {
  command = plan

  variables {
    enable_budget = true
  }

  expect_failures = [aws_budgets_budget.monthly]
}
