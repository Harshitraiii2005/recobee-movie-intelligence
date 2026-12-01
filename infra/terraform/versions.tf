# Terraform and provider pins for the deployed AWS slice (S3 -> Lambda -> S3, DLQ, alarms, budget).
# default_tags stamps project=recobee-assignment on every taggable resource; the teardown check in
# docs/DEPLOY_CHECKLIST.md searches by that tag to prove nothing is left behind.

terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }

  # State: a local terraform.tfstate (git-ignored). That is the simplest option for one person deploying
  # a demo from CloudShell and destroying it the same day. Switch to the remote backend below as soon as
  # more than one person or a CI pipeline (.github/workflows/deploy.yml) runs apply: state must then be
  # shared, versioned and locked. Create the state bucket once by hand (versioning on), then uncomment
  # and run `terraform init -migrate-state`.
  #
  # backend "s3" {
  #   bucket       = "recobee-tfstate-<account-id>-ap-south-1"
  #   key          = "recobee/slice.tfstate"
  #   region       = "ap-south-1"
  #   encrypt      = true
  #   use_lockfile = true # S3-native state locking (Terraform >= 1.10); older versions: dynamodb_table = "<table>"
  # }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project    = var.project
      managed-by = "terraform"
    }
  }
}
