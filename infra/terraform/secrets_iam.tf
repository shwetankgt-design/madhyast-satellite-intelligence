# Secrets. Terraform owns DATABASE_URL; the others are created empty and filled by an operator:
#   echo -n "<value>" | gcloud secrets versions add <secret-id> --data-file=-
locals {
  operator_secrets = ["cdse-password", "pc-subscription-key", "whatsapp-access-token", "webhook-secret"]
}

resource "google_secret_manager_secret" "database_url" {
  secret_id = "${local.name}-database-url"
  labels    = local.labels
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "database_url" {
  secret      = google_secret_manager_secret.database_url.id
  secret_data = local.database_url
}

resource "google_secret_manager_secret" "operator" {
  for_each  = toset(local.operator_secrets)
  secret_id = "${local.name}-${each.value}"
  labels    = local.labels
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

# ---------------------------------------------------------------- service accounts (least privilege)

resource "google_service_account" "api" {
  account_id   = "${local.name}-api"
  display_name = "Madhyast satellite API"
}

resource "google_service_account" "worker" {
  account_id   = "${local.name}-worker"
  display_name = "Madhyast satellite worker and scheduler jobs"
}

resource "google_service_account" "scheduler" {
  account_id   = "${local.name}-sched"
  display_name = "Cloud Scheduler invoker"
}

resource "google_project_iam_member" "sql_client" {
  for_each = toset([google_service_account.api.email, google_service_account.worker.email])
  project  = var.project_id
  role     = "roles/cloudsql.client"
  member   = "serviceAccount:${each.value}"
}

resource "google_secret_manager_secret_iam_member" "db_url" {
  for_each  = toset([google_service_account.api.email, google_service_account.worker.email])
  secret_id = google_secret_manager_secret.database_url.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${each.value}"
}

resource "google_secret_manager_secret_iam_member" "worker_secrets" {
  for_each  = google_secret_manager_secret.operator
  secret_id = each.value.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.worker.email}"
}
