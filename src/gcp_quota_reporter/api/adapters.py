"""Adapter functions translating domain models to API response models."""

from gcp_quota_reporter.api.models.quotas import QuotaMetric
from gcp_quota_reporter.api.models.simulation import SimulationMetric
from gcp_quota_reporter.models import QuotaInfo, SimulatedQuotaInfo, ThresholdConfig


def quota_to_metric(q: QuotaInfo) -> QuotaMetric:
    """Convert a QuotaInfo domain model to a QuotaMetric API response model."""
    return QuotaMetric(
        quota_name=q.name,
        location=q.location,
        limit=q.limit,
        usage=q.usage,
        usage_percent=q.usage_percent,
    )


def simulated_quota_to_metric(sq: SimulatedQuotaInfo, config: ThresholdConfig) -> SimulationMetric:
    """Convert a SimulatedQuotaInfo to a SimulationMetric, evaluating thresholds via config."""
    severity = config.get_severity(sq.projected_usage_percent)
    return SimulationMetric(
        quota_name=sq.name,
        location=sq.location,
        baseline_usage=sq.usage,
        projected_usage=sq.projected_usage,
        projected_usage_percent=sq.projected_usage_percent,
        limit=sq.limit,
        breached_warning=severity is not None,
        breached_critical=severity == "critical",
    )
