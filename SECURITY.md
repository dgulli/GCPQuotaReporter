# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in **GCP Quota Reporter**, please report it responsibly rather than opening a public GitHub issue.

- **Contact:** Open a GitHub Security Advisory (private vulnerability reporting) on the repository.
- **What to include:** A clear description of the issue, reproduction steps, affected component/version, and any suggested remediation.

## Security Best Practices for Operators

- **Avoid service account JSON keys:** Use Application Default Credentials, Workload Identity Federation, attached Cloud Run/GCE service accounts, or service account impersonation.
- **Least-privilege IAM:** Use the provided `terraform/` module to scope permissions strictly to read-only quota/monitoring/service-usage roles and the target Pub/Sub alert topic.
- **REST API deployment:** Deploy behind Cloud Run IAM (`roles/run.invoker`), set `EXPECTED_AUDIENCE` to your service URL, and restrict callers via `ALLOWED_CALLERS`. Both are required; set `TRUST_CLOUD_RUN_IAM=true` in place of `ALLOWED_CALLERS` only when the service requires IAM authentication.
