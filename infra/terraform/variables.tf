# Inputs for the slice. Every default reproduces cloud/aws/deploy.sh, so `terraform apply` with no
# tfvars creates the same thing the bash script does (plus the alarms and SNS topic).
# Copy terraform.tfvars.example to terraform.tfvars (git-ignored) to set your alert email.

variable "region" {
  description = "AWS region for every resource."
  type        = string
  default     = "ap-south-1"
}

variable "project" {
  description = "Value of the `project` tag on every resource (used by the teardown check)."
  type        = string
  default     = "recobee-assignment"
}

variable "alert_email" {
  description = "Email for alarm and budget notifications. Empty = no subscription. AWS sends a confirmation email that must be clicked."
  type        = string
  default     = ""

  validation {
    condition     = var.alert_email == "" || can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alert_email))
    error_message = "alert_email must be empty or a valid email address."
  }
}

variable "log_retention_days" {
  description = "CloudWatch log retention for the Lambda log group."
  type        = number
  default     = 14

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365], var.log_retention_days)
    error_message = "log_retention_days must be a retention value CloudWatch accepts (1-365 in its fixed steps)."
  }
}

variable "reserved_concurrency" {
  description = "Reserved concurrency for the Lambda (cost and blast-radius cap). Use -1 for none: new accounts with a total limit of 10 cannot reserve any."
  type        = number
  default     = 5

  validation {
    condition     = var.reserved_concurrency >= -1
    error_message = "reserved_concurrency must be -1 (unreserved) or a positive number."
  }
}

variable "enable_budget" {
  description = "Create a USD 5/month cost budget that emails alert_email at 20% and 80% of actual spend."
  type        = bool
  default     = false
}
