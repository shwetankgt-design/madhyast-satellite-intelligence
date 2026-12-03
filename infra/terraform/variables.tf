variable "project_id" { type = string }

variable "region" {
  type    = string
  default = "asia-south1"
}

variable "env" {
  type    = string
  default = "production"
  validation {
    condition     = contains(["staging", "production"], var.env)
    error_message = "env must be staging or production"
  }
}

variable "image" {
  type        = string
  description = "Full image reference, e.g. asia-south1-docker.pkg.dev/<project>/madhyast-sat/app:<git-sha>"
}

variable "db_tier" {
  type    = string
  default = "db-custom-2-7680"
}

variable "db_high_availability" {
  type    = bool
  default = true
}

variable "oidc_issuer" { type = string }
variable "oidc_audience" { type = string }
variable "oidc_jwks_url" { type = string }

variable "cors_origins" {
  type        = list(string)
  description = "Web console origin(s) plus the field app WebView origins"
  default     = ["http://localhost", "https://localhost", "capacitor://localhost"]
}

variable "imagery_providers" {
  type    = list(string)
  default = ["planetary_computer", "earth_search"]
}

variable "notify_channels" {
  type    = list(string)
  default = ["log"]
}

variable "alert_email" {
  type        = string
  description = "Ops mailbox for pipeline failure alerts"
}

variable "api_min_instances" {
  type    = number
  default = 1
}
