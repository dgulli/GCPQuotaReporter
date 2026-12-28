# GCP Quota Reporter - Terraform IAM Configuration

This Terraform configuration provisions the dedicated service account, least-privilege IAM roles, and optional Pub/Sub alert topic required for the GCP Quota Reporter.

## Provisioned Roles

| Role | Scope | Purpose |
|------|-------|---------|
| `roles/cloudquotas.viewer` | Org or Folder | Read quota limits and metadata via Cloud Quotas API |
| `roles/serviceusage.serviceUsageViewer` | Org or Folder | List enabled APIs per project via Service Usage API |
| `roles/monitoring.viewer` | Org or Folder | Query quota usage time series via Cloud Monitoring API |
| `roles/resourcemanager.folderViewer` | Org or Folder | Recursively list folders and projects |
| `roles/resourcemanager.organizationViewer` | Org (when `org_id` set) | Read organization metadata |
| `roles/pubsub.publisher` | Pub/Sub Topic | Publish threshold alerts (when `create_pubsub_topic = true`) |
| `roles/datastore.user` | Project | Persist REST API job state in Firestore (when `enable_firestore_jobs = true`) |

## Usage

```bash
cd terraform
terraform init
terraform plan -var="project_id=YOUR_PROJECT" -var="org_id=YOUR_ORG_ID"
terraform apply -var="project_id=YOUR_PROJECT" -var="org_id=YOUR_ORG_ID"
```

## Authentication Best Practices

Avoid creating or downloading JSON service account keys. Instead:
- **Cloud Run / GKE / GCE:** Attach the provisioned service account directly to the workload.
- **CI/CD (GitHub Actions, GitLab, etc.):** Authenticate via **Workload Identity Federation**.
- **Local testing:** Impersonate the service account with `gcloud auth application-default login --impersonate-service-account=<SA_EMAIL>`.
