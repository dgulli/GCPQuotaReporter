"""GCP Quota Reporter - Monitor and report on GCP quota usage.

Public domain objects for programmatic use:
- ``QuotaInfo`` / ``SimulatedQuotaInfo`` — quota data models
- ``ThresholdConfig`` — warning/critical threshold configuration
- ``AlertEvent`` — alerting event model
- ``QuotaClient`` — low-level Cloud Quotas API client
- ``ProjectDiscovery`` — GCP project enumeration
- ``QuotaReporter`` — report generation (markdown / JSON / CSV)
- ``QuotaAlerter`` — Pub/Sub-backed alerter

For the REST API entry point, see ``gcp_quota_reporter.api``.
For the CLI, use the ``gcp-quota-reporter`` command.
"""

__version__ = "0.1.0"

from gcp_quota_reporter.alerter import QuotaAlerter
from gcp_quota_reporter.client import QuotaClient
from gcp_quota_reporter.discovery import ProjectDiscovery
from gcp_quota_reporter.models import AlertEvent, QuotaInfo, SimulatedQuotaInfo, ThresholdConfig
from gcp_quota_reporter.reporter import QuotaReporter

__all__ = [
    "AlertEvent",
    "ProjectDiscovery",
    "QuotaAlerter",
    "QuotaClient",
    "QuotaInfo",
    "QuotaReporter",
    "SimulatedQuotaInfo",
    "ThresholdConfig",
    "__version__",
]
