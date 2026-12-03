resource "google_monitoring_notification_channel" "ops" {
  display_name = "Madhyast ops"
  type         = "email"
  labels       = { email_address = var.alert_email }
}

# Worker logs `job failed` with status=dead after the last retry.
resource "google_logging_metric" "dead_jobs" {
  name   = "${local.name}-dead-jobs"
  filter = "resource.type=\"cloud_run_job\" AND jsonPayload.message=\"job failed\" AND jsonPayload.status=\"dead\""
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
  }
}

resource "google_monitoring_alert_policy" "dead_jobs" {
  display_name          = "Madhyast: pipeline job gave up after retries"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.ops.id]
  conditions {
    display_name = "dead jobs > 0"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.dead_jobs.name}\" AND resource.type=\"cloud_run_job\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }
}

resource "google_monitoring_uptime_check_config" "api" {
  display_name = "Madhyast satellite API /ready"
  timeout      = "10s"
  period       = "300s"
  http_check {
    path    = "/ready"
    use_ssl = true
  }
  monitored_resource {
    type = "uptime_url"
    labels = {
      project_id = var.project_id
      host       = trimprefix(google_cloud_run_v2_service.api.uri, "https://")
    }
  }
}

resource "google_monitoring_alert_policy" "api_down" {
  display_name          = "Madhyast: API not ready"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.ops.id]
  conditions {
    display_name = "uptime check failing"
    condition_threshold {
      filter          = "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND resource.type=\"uptime_url\" AND metric.label.check_id=\"${google_monitoring_uptime_check_config.api.uptime_check_id}\""
      comparison      = "COMPARISON_LT"
      threshold_value = 1
      duration        = "600s"
      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_FRACTION_TRUE"
        cross_series_reducer = "REDUCE_MEAN"
        group_by_fields      = ["resource.label.host"]
      }
    }
  }
}

output "api_url" { value = google_cloud_run_v2_service.api.uri }
output "sql_connection_name" { value = google_sql_database_instance.main.connection_name }
output "image_repository" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}
