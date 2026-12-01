# tflint config: Terraform best-practice rules plus AWS-specific checks (invalid instance types,
# runtimes, regions, ...). Run: tflint --init && tflint
plugin "terraform" {
  enabled = true
  preset  = "recommended"
}

plugin "aws" {
  enabled = true
  version = "0.50.0"
  source  = "github.com/terraform-linters/tflint-ruleset-aws"
}
