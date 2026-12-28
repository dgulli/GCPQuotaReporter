# GCP Quota Reporter

A Python CLI and FastAPI REST API for monitoring, reporting, and capacity-planning (via what-if simulation) of Google Cloud Platform (GCP) quota usage across organizations, folders, and projects.

## Features

- **Organization/Folder-wide scanning** - Discover and report on quotas across all active projects via Resource Manager, Service Usage, Cloud Quotas, and Cloud Monitoring APIs
- **Multiple output formats** - Markdown (primary), JSON, CSV
- **What-if deployment simulation** - Project quota utilization before deploying new infrastructure using YAML/JSON cost templates
- **Empirical GKE quota cost discovery** - Automatically measure the quota delta of a GKE cluster in a sandbox project to generate accurate simulation templates
- **Threshold alerting & Pub/Sub integration** - Configurable warning (70%) and critical (90%) thresholds with structured Pub/Sub alert publishing
- **Keyless native GCP auth** - Uses Application Default Credentials (ADC), Workload Identity Federation, or Service Account impersonation (no JSON keys required)

## Architecture

The GCP Quota Reporter separates concerns across project discovery, quota & usage collection, simulation, reporting, and alerting, exposed through both a Click CLI and a FastAPI REST API.

```mermaid
%%{init: {'theme': 'neutral', 'flowchart': {'curve': 'linear'}} }%%
flowchart TD
    User([User / CI/CD])

    subgraph Entry["Entry Points"]
        direction LR
        CLI["CLI - click"]
        API["REST API - FastAPI"]
    end

    subgraph Core["Core Modules"]
        direction LR
        Discovery["Discovery"]
        Client["Quota Client"]
        Monitoring["Monitoring"]
        Simulator["Simulator"]
        Reporter["Reporter"]
        Alerter["Alerter"]
    end

    subgraph GCP["Google Cloud APIs"]
        direction LR
        CRM["Resource Manager"]
        SU["Service Usage"]
        CQ["Cloud Quotas"]
        CM["Cloud Monitoring"]
        PS["Pub/Sub"]
    end

    User --> CLI & API
    CLI & API --> Discovery & Client & Simulator & Reporter & Alerter

    Discovery --> CRM
    Client --> SU & CQ
    Client --> Monitoring --> CM
    Alerter --> PS
    Reporter -.-> User
```

## Installation

```bash
# Clone the repository
git clone https://github.com/dgulli/GCPQuotaReporter.git
cd GCPQuotaReporter

# Install with uv (CLI only)
uv sync

# Or include REST API server dependencies
uv sync --extra server
```

## Authentication

The tool uses Application Default Credentials (ADC). For local development, authenticate and configure a quota project (so Cloud Monitoring queries are not billed against the shared gcloud SDK OAuth project):

```bash
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
# Or set GOOGLE_CLOUD_QUOTA_PROJECT=YOUR_PROJECT_ID in your environment
```

For automated environments (CI/CD, Cloud Run, GKE), prefer **Workload Identity Federation**, **attached service accounts**, or **service account impersonation** (`--impersonate-service-account`) rather than exported service account JSON keys.

### Required IAM Roles

| Role | Scope | Purpose |
|------|-------|---------|
| `roles/cloudquotas.viewer` | Org / Folder / Project | Read quota limits and metadata via Cloud Quotas API |
| `roles/serviceusage.serviceUsageViewer` | Org / Folder / Project | Enumerate enabled APIs per project via Service Usage API |
| `roles/monitoring.viewer` | Org / Folder / Project | Query quota consumption metrics via Cloud Monitoring API |
| `roles/resourcemanager.folderViewer` | Org / Folder | Discover projects recursively in the organization or folder |
| `roles/resourcemanager.organizationViewer` | Org | Read organization metadata |
| `roles/pubsub.publisher` | Alert Topic / Project | Publish threshold alerts to Pub/Sub (optional) |
| `roles/datastore.user` | API Project | Persist async discovery job state in Firestore (optional, REST API) |

## Usage

### Generate Reports

```bash
# Report on an organization
gcp-quota-reporter report --org 123456789 -o report.md

# Report on a folder
gcp-quota-reporter report --folder 987654321 --format json

# Report on specific projects
gcp-quota-reporter report --project my-project-1 --project my-project-2

# Filter by service
gcp-quota-reporter report --org 123456789 --service compute.googleapis.com

# Only show quotas above 50% usage
gcp-quota-reporter report --org 123456789 --threshold 50
```

### Check Thresholds & Alert

```bash
# Check with default thresholds (warning: 70%, critical: 90%)
gcp-quota-reporter check --org 123456789

# Custom thresholds
gcp-quota-reporter check --org 123456789 --warning 60 --critical 80

# Publish alerts to Pub/Sub
gcp-quota-reporter check --org 123456789 \
  --pubsub-topic projects/my-project/topics/quota-alerts
```

**Exit codes:**
- `0` - All quotas OK
- `1` - Warning threshold exceeded
- `2` - Critical threshold exceeded

### Simulate Deployments

The `simulate` command forecasts the quota impact of deploying new infrastructure (e.g., multi-project workload environments or GKE clusters) before actual deployment. It runs in memory by:
1. Fetching current live GCP quota usage and limits.
2. Adding the resource costs defined in a local template (multiplied by `--multiplier`).
3. Computing projected usage percentages.
4. Generating a Before & After report and triggering threshold alerts if limits would be breached.

#### 1. Define a Quota Cost Template

Create a YAML or JSON file defining the quota costs for a single deployment unit using quota identifiers: the metric (`compute.googleapis.com/cpus`), `service/quota_id` (`compute.googleapis.com/CPUS-per-project-region`), or `quota_id`. Matching ignores case. Keys that match no quota are reported as warnings and have no effect.

**Example: `workload_costs.yaml`**
```yaml
resources:
  "compute.googleapis.com/cpus": 150
  "compute.googleapis.com/in_use_addresses": 5
  "compute.googleapis.com/networks": 1
```

#### 2. Run the Simulation

```bash
# Simulate deploying 3 workload units into a target project
gcp-quota-reporter simulate \
  --project my-target-project \
  --template workload_costs.yaml \
  --region us-central1 \
  --multiplier 3
```

Regional and zonal costs apply only to the location you deploy to. Pass `--region` for regional quotas and `--zone` for zonal ones; the command stops with an error if a needed location is missing.

Like `check`, `simulate` returns exit codes based on projected threshold breaches (`0` = OK, `1` = Warning, `2` = Critical) and supports `--pubsub-topic`.

### List Projects

```bash
# List projects in an organization
gcp-quota-reporter list-projects --org 123456789

# List projects in a folder
gcp-quota-reporter list-projects --folder 987654321
```

### Discover GKE Quota Costs

To avoid guessing which quotas a complex resource like a GKE cluster consumes, `discover gke` empirically measures the quota delta in a disposable sandbox project:

1. **Snapshot**: Records baseline quota usage in the target project.
2. **Deploy**: Provisions a temporary GKE cluster via `gcloud`. `--cluster-name` is a prefix; a unique suffix is added so cleanup can never delete an existing cluster.
3. **Measure**: Polls allocation quota usage until the change settles, for up to `--settle-timeout` minutes (default 30), and calculates the delta across enabled services. Rate quotas are excluded because they measure API traffic.
4. **Teardown**: Deletes the temporary GKE cluster (including on failure) to avoid ongoing costs.
5. **Export**: Writes a YAML template directly compatible with `gcp-quota-reporter simulate --template`.

```bash
gcp-quota-reporter discover gke \
  --project my-sandbox-project \
  --zone us-central1-a \
  --machine-type n4-standard-4 \
  --num-nodes 3 \
  --out n4_cluster_costs.yaml
```

## Infrastructure (Terraform)

The [`terraform/`](terraform/) directory provisions the dedicated service account, least-privilege IAM roles, and optional Pub/Sub alert topic.

```bash
cd terraform
terraform init
terraform plan -var="project_id=YOUR_PROJECT" -var="org_id=YOUR_ORG_ID"
terraform apply -var="project_id=YOUR_PROJECT" -var="org_id=YOUR_ORG_ID"
```

See [terraform/README.md](terraform/README.md) for all variables, outputs, and keyless authentication options.

## REST API

The FastAPI service provides REST parity with the CLI.

### Running Locally

```bash
uv sync --extra server
uv run uvicorn gcp_quota_reporter.api.main:app --reload --port 8080
```

Interactive OpenAPI docs are available at `http://127.0.0.1:8080/docs`.

### Authentication & Authorization

API endpoints require a Google-signed OIDC identity token in the `Authorization: Bearer <token>` header:

```bash
TOKEN=$(gcloud auth print-identity-token \
  --impersonate-service-account="caller@my-project.iam.gserviceaccount.com" \
  --audiences="https://your-service.run.app" --include-email)
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8080/api/v1/discovery/projects?org_id=123456789"
```

**Security configuration environment variables:**
- `EXPECTED_AUDIENCE`: Expected OIDC `aud` claim (e.g., your Cloud Run service URL). **Required**; requests fail closed with HTTP 500 if unset.
- `ALLOWED_CALLERS`: Comma-separated list of authorized caller emails/service accounts. **Required** unless `TRUST_CLOUD_RUN_IAM` applies, because any Google service account can obtain a valid token for your audience.
- `TRUST_CLOUD_RUN_IAM`: Set to `true` on Cloud Run to rely on `roles/run.invoker` instead of `ALLOWED_CALLERS`. Only do this if the service requires authentication; never with public access.

**Calling the API behind Cloud Run IAM:** Cloud Run can remove the signature from the token it checks, which would make the API's own check fail. Send the token in both headers: Cloud Run checks `X-Serverless-Authorization` and leaves `Authorization` for the API.

```bash
curl -H "X-Serverless-Authorization: Bearer $TOKEN" -H "Authorization: Bearer $TOKEN" \
  "https://your-service.run.app/api/v1/discovery/projects?org_id=123456789"
```

### Docker & Cloud Run Deployment

```bash
docker build -t gcp-quota-reporter-api .
docker run -p 8080:8080 \
  -e EXPECTED_AUDIENCE=http://localhost:8080 \
  -e ALLOWED_CALLERS=caller@my-project.iam.gserviceaccount.com \
  gcp-quota-reporter-api
```

> **Cloud Run Note for `POST /api/v1/discovery/gke`:** Long-running GKE discovery runs as a background task after returning `202 Accepted` and requires the `gcloud` CLI. Under Cloud Run's default request-based billing, CPU is throttled once an HTTP response is returned. If using this endpoint on Cloud Run, either configure **instance-based billing** (`--no-cpu-throttling`) or offload discovery executions to **Cloud Run Jobs**.

## Development

```bash
# Install all dev + server dependencies
uv sync --extra dev --extra server

# Lint
uv run ruff check .

# Run tests with coverage
uv run pytest tests/ -v --cov=src/gcp_quota_reporter
```

## Project Structure

```text
GCPQuotaReporter/
├── src/gcp_quota_reporter/
│   ├── __init__.py      # Package exports
│   ├── models.py        # Pydantic data models
│   ├── discovery.py     # Project discovery from org/folder
│   ├── client.py        # Cloud Quotas & Service Usage API client
│   ├── monitoring.py    # Cloud Monitoring quota usage fetcher
│   ├── simulator.py     # Quota projection logic
│   ├── reporter.py      # Markdown/JSON/CSV report generation
│   ├── alerter.py       # Threshold checking & Pub/Sub alerting
│   ├── cli.py           # Click CLI
│   ├── api/             # FastAPI application
│   │   ├── main.py      # App factory and exception handlers
│   │   ├── dependencies.py  # OIDC token & caller verification
│   │   ├── jobs_store.py    # In-memory / Firestore job state
│   │   ├── adapters.py  # Domain-to-API model adapters
│   │   ├── models/      # Request/response Pydantic models
│   │   └── routers/     # quotas, simulation, discovery, jobs
│   └── workflows/
│       └── gke_discovery.py  # GKE cluster create/destroy quota measurement
├── terraform/           # Least-privilege IAM & Pub/Sub provisioning
├── tests/               # pytest unit & API tests
├── Dockerfile           # Non-root production API container
└── pyproject.toml       # Project metadata & dependencies
```

## License

Apache 2.0 — see [LICENSE](LICENSE) for details.
