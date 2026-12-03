# Madhyast Satellite Intelligence on GCP (asia-south1, Mumbai).
# Cloud SQL (PostgreSQL 16 + PostGIS) | Cloud Run API | Cloud Run Jobs (worker, scheduler-tick, migrate)
# Cloud Scheduler | Secret Manager | Artifact Registry | Cloud Monitoring alerts

terraform {
  required_version = ">= 1.6"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 6.10" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
  backend "gcs" {} # terraform init -backend-config="bucket=<state-bucket>" -backend-config="prefix=madhyast-sat"
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  name   = "madhyast-sat"
  labels = { app = "madhyast-satellite", env = var.env }
  apis = ["run.googleapis.com", "sqladmin.googleapis.com", "secretmanager.googleapis.com",
    "cloudscheduler.googleapis.com", "artifactregistry.googleapis.com", "monitoring.googleapis.com",
  "logging.googleapis.com", "iam.googleapis.com", "storage.googleapis.com"]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  repository_id = local.name
  location      = var.region
  format        = "DOCKER"
  labels        = local.labels
  depends_on    = [google_project_service.apis]
}
