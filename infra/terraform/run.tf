locals {
  common_env = {
    MSAT_ENV                     = var.env
    MSAT_LOG_LEVEL               = "INFO"
    MSAT_AUTH_MODE               = "oidc"
    MSAT_OIDC_ISSUER             = var.oidc_issuer
    MSAT_OIDC_AUDIENCE           = var.oidc_audience
    MSAT_OIDC_JWKS_URL           = var.oidc_jwks_url
    MSAT_CORS_ORIGINS            = jsonencode(var.cors_origins)
    MSAT_IMAGERY_PROVIDERS       = jsonencode(var.imagery_providers)
    MSAT_NOTIFY_CHANNELS_ENABLED = jsonencode(var.notify_channels)
  }
  sql_connection = google_sql_database_instance.main.connection_name
}

# ---------------------------------------------------------------- API (Cloud Run service)

resource "google_cloud_run_v2_service" "api" {
  name     = "${local.name}-api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL" # put an external HTTPS LB + Cloud Armor in front for WAF/rate limits
  labels   = local.labels

  template {
    service_account       = google_service_account.api.email
    execution_environment = "EXECUTION_ENVIRONMENT_GEN2" # needed for the Cloud Storage volume
    scaling {
      min_instance_count = var.api_min_instances
      max_instance_count = 10
    }
    volumes {
      name = "cloudsql"
      cloud_sql_instance { instances = [local.sql_connection] }
    }
    volumes {
      name = "media"
      gcs {
        bucket    = google_storage_bucket.media.name
        read_only = false
      }
    }
    containers {
      image = var.image
      args  = ["api", "--port", "8080", "--workers", "2"]
      ports { container_port = 8080 }
      resources {
        limits = { cpu = "1", memory = "1Gi" }
      }
      dynamic "env" {
        for_each = local.common_env
        content {
          name  = env.key
          value = env.value
        }
      }
      env {
        name = "MSAT_DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.database_url.secret_id
            version = "latest"
          }
        }
      }
      env {
        name  = "MSAT_MEDIA_DIR"
        value = "/media"
      }
      env {
        name = "MSAT_MEDIA_SIGNING_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.media_signing_key.secret_id
            version = "latest"
          }
        }
      }
      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
      volume_mounts {
        name       = "media"
        mount_path = "/media"
      }
      startup_probe {
        http_get { path = "/health" }
      }
      liveness_probe {
        http_get { path = "/health" }
      }
    }
  }
  depends_on = [google_secret_manager_secret_version.database_url, google_storage_bucket_iam_member.api_media,
  google_secret_manager_secret_version.media_signing_key, google_secret_manager_secret_iam_member.api_media_key]
}

# The API is protected by its own OIDC token check; Cloud Run lets the request through to it.
resource "google_cloud_run_v2_service_iam_member" "public" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# ---------------------------------------------------------------- jobs

locals {
  jobs = {
    worker    = { args = ["worker", "--drain"], timeout = "3600s", memory = "4Gi", cpu = "2" }
    scheduler = { args = ["scheduler-tick"], timeout = "120s", memory = "512Mi", cpu = "1" }
    migrate   = { args = ["--help"], timeout = "600s", memory = "512Mi", cpu = "1" } # overridden below
  }
}

resource "google_cloud_run_v2_job" "job" {
  for_each = local.jobs
  name     = "${local.name}-${each.key}"
  location = var.region
  labels   = local.labels

  template {
    task_count = 1
    template {
      service_account = google_service_account.worker.email
      timeout         = each.value.timeout
      max_retries     = 1
      volumes {
        name = "cloudsql"
        cloud_sql_instance { instances = [local.sql_connection] }
      }
      containers {
        image   = var.image
        command = each.key == "migrate" ? ["alembic"] : null
        args    = each.key == "migrate" ? ["upgrade", "head"] : each.value.args
        resources {
          limits = { cpu = each.value.cpu, memory = each.value.memory }
        }
        dynamic "env" {
          for_each = local.common_env
          content {
            name  = env.key
            value = env.value
          }
        }
        env {
          name = "MSAT_DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.database_url.secret_id
              version = "latest"
            }
          }
        }
        env {
          name = "MSAT_WHATSAPP_ACCESS_TOKEN"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.operator["whatsapp-access-token"].secret_id
              version = "latest"
            }
          }
        }
        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }
  depends_on = [google_secret_manager_secret_version.database_url]
}

# ---------------------------------------------------------------- Cloud Scheduler -> jobs

resource "google_cloud_run_v2_job_iam_member" "scheduler_invoker" {
  for_each = toset(["worker", "scheduler"])
  name     = google_cloud_run_v2_job.job[each.value].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_scheduler_job" "trigger" {
  for_each  = { scheduler = "*/5 * * * *", worker = "1-59/5 * * * *" }
  name      = "${local.name}-${each.key}"
  region    = var.region
  schedule  = each.value
  time_zone = "Asia/Kolkata"

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.job[each.key].name}:run"
    oauth_token {
      service_account_email = google_service_account.scheduler.email
    }
  }
  retry_config { retry_count = 1 }
  depends_on = [google_project_service.apis]
}
