# GCP Quota Reporter - IAM Configuration
#
# This Terraform configuration provisions the least-privilege IAM roles and
# optional Pub/Sub alert topic required for the GCP Quota Reporter to run at
# organization or folder scope.
#
# Compatible with OpenTofu.

terraform {
  required_version = ">= 1.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 5.0"
    }
  }
}

# -----------------------------------------------------------------------------
# VARIABLES
# -----------------------------------------------------------------------------

variable "project_id" {
  description = "GCP project ID for Pub/Sub topic, Firestore jobs, and service account"
  type        = string
}

variable "org_id" {
  description = "Organization ID to grant permissions on (optional if using folder scope)"
  type        = string
  default     = null
}

variable "folder_id" {
  description = "Folder ID to grant permissions on (optional if using org scope)"
  type        = string
  default     = null
}

variable "create_service_account" {
  description = "Whether to create a dedicated service account"
  type        = bool
  default     = true
}

variable "service_account_id" {
  description = "Service account ID (only used if create_service_account is true)"
  type        = string
  default     = "gcp-quota-reporter"
}

variable "create_pubsub_topic" {
  description = "Whether to create a Pub/Sub topic for alerts"
  type        = bool
  default     = true
}

variable "pubsub_topic_name" {
  description = "Name of the Pub/Sub topic for alerts"
  type        = string
  default     = "quota-alerts"
}

variable "enable_firestore_jobs" {
  description = "Grant roles/datastore.user on project_id for REST API Firestore job persistence"
  type        = bool
  default     = false
}

# -----------------------------------------------------------------------------
# SERVICE ACCOUNT
# -----------------------------------------------------------------------------

resource "google_service_account" "quota_reporter" {
  count = var.create_service_account ? 1 : 0

  project      = var.project_id
  account_id   = var.service_account_id
  display_name = "GCP Quota Reporter"
  description  = "Least-privilege service account for GCP Quota Reporter"
}

locals {
  service_account_email  = var.create_service_account ? google_service_account.quota_reporter[0].email : null
  service_account_member = var.create_service_account ? "serviceAccount:${google_service_account.quota_reporter[0].email}" : null
}

# -----------------------------------------------------------------------------
# ORGANIZATION-LEVEL IAM (if org_id is provided)
# -----------------------------------------------------------------------------

resource "google_organization_iam_member" "quota_viewer" {
  count = var.org_id != null && var.create_service_account ? 1 : 0

  org_id = var.org_id
  role   = "roles/cloudquotas.viewer"
  member = local.service_account_member
}

resource "google_organization_iam_member" "service_usage_viewer" {
  count = var.org_id != null && var.create_service_account ? 1 : 0

  org_id = var.org_id
  role   = "roles/serviceusage.serviceUsageViewer"
  member = local.service_account_member
}

resource "google_organization_iam_member" "org_viewer" {
  count = var.org_id != null && var.create_service_account ? 1 : 0

  org_id = var.org_id
  role   = "roles/resourcemanager.organizationViewer"
  member = local.service_account_member
}

resource "google_organization_iam_member" "folder_viewer" {
  count = var.org_id != null && var.create_service_account ? 1 : 0

  org_id = var.org_id
  role   = "roles/resourcemanager.folderViewer"
  member = local.service_account_member
}

resource "google_organization_iam_member" "monitoring_viewer" {
  count = var.org_id != null && var.create_service_account ? 1 : 0

  org_id = var.org_id
  role   = "roles/monitoring.viewer"
  member = local.service_account_member
}

# -----------------------------------------------------------------------------
# FOLDER-LEVEL IAM (if folder_id is provided instead of org_id)
# -----------------------------------------------------------------------------

resource "google_folder_iam_member" "quota_viewer" {
  count = var.folder_id != null && var.org_id == null && var.create_service_account ? 1 : 0

  folder = "folders/${var.folder_id}"
  role   = "roles/cloudquotas.viewer"
  member = local.service_account_member
}

resource "google_folder_iam_member" "service_usage_viewer" {
  count = var.folder_id != null && var.org_id == null && var.create_service_account ? 1 : 0

  folder = "folders/${var.folder_id}"
  role   = "roles/serviceusage.serviceUsageViewer"
  member = local.service_account_member
}

resource "google_folder_iam_member" "folder_viewer" {
  count = var.folder_id != null && var.org_id == null && var.create_service_account ? 1 : 0

  folder = "folders/${var.folder_id}"
  role   = "roles/resourcemanager.folderViewer"
  member = local.service_account_member
}

resource "google_folder_iam_member" "monitoring_viewer" {
  count = var.folder_id != null && var.org_id == null && var.create_service_account ? 1 : 0

  folder = "folders/${var.folder_id}"
  role   = "roles/monitoring.viewer"
  member = local.service_account_member
}

# -----------------------------------------------------------------------------
# OPTIONAL FIRESTORE ACCESS (for REST API async job state)
# -----------------------------------------------------------------------------

resource "google_project_iam_member" "firestore_user" {
  count = var.enable_firestore_jobs && var.create_service_account ? 1 : 0

  project = var.project_id
  role    = "roles/datastore.user"
  member  = local.service_account_member
}

# -----------------------------------------------------------------------------
# PUB/SUB TOPIC FOR ALERTS
# -----------------------------------------------------------------------------

resource "google_pubsub_topic" "quota_alerts" {
  count = var.create_pubsub_topic ? 1 : 0

  project = var.project_id
  name    = var.pubsub_topic_name

  labels = {
    purpose = "quota-alerts"
    managed = "terraform"
  }
}

resource "google_pubsub_topic_iam_member" "publisher" {
  count = var.create_pubsub_topic && var.create_service_account ? 1 : 0

  project = var.project_id
  topic   = google_pubsub_topic.quota_alerts[0].name
  role    = "roles/pubsub.publisher"
  member  = local.service_account_member
}

# -----------------------------------------------------------------------------
# OUTPUTS
# -----------------------------------------------------------------------------

output "service_account_email" {
  description = "Email of the created service account"
  value       = local.service_account_email
}

output "pubsub_topic" {
  description = "Full path of the Pub/Sub topic"
  value       = var.create_pubsub_topic ? google_pubsub_topic.quota_alerts[0].id : null
}

output "usage_instructions" {
  description = "Keyless authentication and usage instructions for the quota reporter"
  value       = <<-EOT
    # Recommended (keyless): attach the service account directly on Cloud Run / GKE / GCE,
    # or use Workload Identity Federation in CI/CD (avoid exported JSON keys).

    # Local impersonation (requires roles/iam.serviceAccountTokenCreator on the SA):
    gcloud auth application-default login \
      --impersonate-service-account=${local.service_account_email != null ? local.service_account_email : "SERVICE_ACCOUNT_EMAIL"}

    # Run the quota reporter:
    gcp-quota-reporter report --org ${var.org_id != null ? var.org_id : "YOUR_ORG_ID"} -o report.md

    # Check with alerts:
    gcp-quota-reporter check --org ${var.org_id != null ? var.org_id : "YOUR_ORG_ID"} \
      --pubsub-topic ${var.create_pubsub_topic ? google_pubsub_topic.quota_alerts[0].id : "projects/PROJECT/topics/TOPIC"}
  EOT
}
