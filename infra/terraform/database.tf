resource "google_sql_database_instance" "main" {
  name                = "${local.name}-pg"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = true

  settings {
    tier              = var.db_tier
    availability_type = var.db_high_availability ? "REGIONAL" : "ZONAL"
    disk_autoresize   = true
    disk_type         = "PD_SSD"
    user_labels       = local.labels

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      start_time                     = "20:30" # 02:00 IST
      backup_retention_settings { retained_backups = 30 }
    }

    ip_configuration {
      ipv4_enabled = true # reachable only through the Cloud SQL connector (IAM), no authorised networks
      ssl_mode     = "ENCRYPTED_ONLY"
    }

    maintenance_window {
      day  = 7
      hour = 21
    }

    insights_config {
      query_insights_enabled = true
    }

    database_flags {
      name  = "max_connections"
      value = "200"
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_sql_database" "app" {
  name     = "madhyast"
  instance = google_sql_database_instance.main.name
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "google_sql_user" "app" {
  name     = "madhyast"
  instance = google_sql_database_instance.main.name
  password = random_password.db.result
}

locals {
  # Cloud Run mounts the Cloud SQL socket at /cloudsql/<connection-name>
  database_url = "postgresql+psycopg://madhyast:${random_password.db.result}@/madhyast?host=/cloudsql/${google_sql_database_instance.main.connection_name}"
}
