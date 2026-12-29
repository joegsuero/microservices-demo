variable "region" {
  type    = string
  default = "us-east-1"
}

variable "admin_cidrs" {
  description = "Who can reach the API of the cluster: your address, as 203.0.113.7/32. up.sh fills it in."
  type        = list(string)
  validation {
    condition     = length(var.admin_cidrs) > 0 && !contains(var.admin_cidrs, "0.0.0.0/0")
    error_message = "Name your own address: 0.0.0.0/0 is everyone."
  }
}

variable "db_admin_password" {
  description = "Of marketplace_admin in RDS. up.sh takes it from production/secrets/db-admin."
  type        = string
  sensitive   = true
  ephemeral   = true
}

variable "kubernetes_version" {
  description = "One in standard support: in extended support the cluster costs six times as much."
  type        = string
  default     = "1.36"
}

variable "node_type" {
  description = "x86, like the image that `docker build` makes on most computers."
  type        = string
  default     = "t3.medium"
}

variable "node_count" {
  type    = number
  default = 2
}

variable "alert_email" {
  description = "Where to send a warning when the month passes half of monthly_budget. Empty: no warnings."
  type        = string
  default     = ""
}

variable "monthly_budget" {
  description = "In dollars. It warns and stops nothing: for that, a spend limit in AWS Settings."
  type        = number
  default     = 20
}
