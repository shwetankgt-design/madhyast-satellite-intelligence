# Photo evidence from LRP field checks. Cloud Run instance disks are temporary and not shared between instances,
# so the API mounts this bucket at /media (MSAT_MEDIA_DIR). Private, versioned, never public.
resource "google_storage_bucket" "media" {
  name                        = "${var.project_id}-${local.name}-media"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = local.labels
  versioning { enabled = true }
  lifecycle_rule {
    condition {
      days_since_noncurrent_time = 30
      with_state                 = "ARCHIVED"
    }
    action { type = "Delete" }
  }
  depends_on = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "api_media" {
  bucket = google_storage_bucket.media.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.api.email}"
}

# Signs the short-lived photo links (media.py). Generated here, kept in Secret Manager, readable by the API only.
resource "random_password" "media_signing_key" {
  length  = 48
  special = false
}

resource "google_secret_manager_secret" "media_signing_key" {
  secret_id = "${local.name}-media-signing-key"
  labels    = local.labels
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "media_signing_key" {
  secret      = google_secret_manager_secret.media_signing_key.id
  secret_data = random_password.media_signing_key.result
}

resource "google_secret_manager_secret_iam_member" "api_media_key" {
  secret_id = google_secret_manager_secret.media_signing_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.api.email}"
}
