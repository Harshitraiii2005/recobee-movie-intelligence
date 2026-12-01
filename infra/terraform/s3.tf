# One private bucket holds the three data zones as prefixes: raw/ (input, triggers the Lambda),
# processed/ (clean records + features) and rejects/ (row-level validation log). Versioning gives
# data versioning and lineage (the Lambda writes the input VersionId into every output).

data "aws_caller_identity" "current" {}

locals {
  account_id    = data.aws_caller_identity.current.account_id
  bucket_name   = "recobee-movie-intel-${local.account_id}-${var.region}"
  function_name = "recobee-raw-processor"
}

resource "aws_s3_bucket" "data" {
  #checkov:skip=CKV_AWS_18:Access logging needs a second bucket and adds cost; CloudTrail management events cover the demo (SECURITY_NOTES.md).
  #checkov:skip=CKV_AWS_144:Cross-region replication doubles storage cost; not needed for a disposable demo bucket.
  #checkov:skip=CKV_AWS_145:SSE-S3 instead of a customer-managed KMS key (USD 1/month per key); data is public film statistics.
  bucket = local.bucket_name

  # Deliberate: lets `terraform destroy` delete the bucket together with every object version, so the
  # teardown leaves nothing behind. In production you would set this to false to protect the data.
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket                  = aws_s3_bucket.data.id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256" # SSE-S3: free, encrypted at rest by default
    }
  }
}

resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket     = aws_s3_bucket.data.id
  depends_on = [aws_s3_bucket_versioning.data]

  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30 # keep 30 days of history, then stop paying for old versions
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}
