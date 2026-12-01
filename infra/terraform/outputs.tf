# Values printed after apply. `make tf-test` reads bucket_name and function_name from here, and
# test_command is a copy-paste manual check of the trigger.

output "bucket_name" {
  value = aws_s3_bucket.data.id
}

output "function_name" {
  value = aws_lambda_function.processor.function_name
}

output "function_arn" {
  value = aws_lambda_function.processor.arn
}

output "function_version" {
  description = "Latest published (immutable) Lambda version."
  value       = aws_lambda_function.processor.version
}

output "dlq_url" {
  value = aws_sqs_queue.dlq.url
}

output "log_group" {
  value = aws_cloudwatch_log_group.lambda.name
}

output "alerts_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "region" {
  description = "Region of the slice; make tf-test passes it to the smoke test."
  value       = var.region
}

output "test_command" {
  description = "Run from the repo root: upload the sample, then follow the Lambda logs."
  value       = "aws s3 cp cloud/aws/sample_data/csm_sample_40.csv s3://${aws_s3_bucket.data.id}/raw/csm/csm_sample_40_manual.csv && aws logs tail ${aws_cloudwatch_log_group.lambda.name} --since 5m --follow"
}
