"""Pydantic models for GCP Quota Reporter."""

from datetime import UTC, datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, computed_field


def _percent_of_limit(value: float, limit: float, has_finite_limit: bool) -> float:
    """Return value as a percentage of limit; any use of a zero limit counts as 100%."""
    if not has_finite_limit:
        return 0.0
    if limit == 0:
        return 100.0 if value > 0 else 0.0
    return round((value / limit) * 100, 2)


class QuotaInfo(BaseModel):
    """Quota information retrieved from Cloud Quotas API.

    Represents a single quota with its current usage and limit.
    """

    project_id: str = Field(description="GCP project ID")
    service: str = Field(description="Service name, e.g., 'compute.googleapis.com'")
    quota_id: str = Field(description="Unique quota identifier")
    metric: str | None = Field(
        default=None,
        description="Cloud Monitoring quota metric name, e.g., 'compute.googleapis.com/cpus'",
    )
    name: str = Field(description="Human-readable quota name")
    quota_type: Literal["allocation", "rate", "concurrent"] = Field(description="Type of quota")
    scope: Literal["global", "regional", "zonal"] = Field(
        description="Geographic scope of the quota"
    )
    region: str | None = Field(default=None, description="Region or zone the row applies to")
    applicable_locations: list[str] = Field(
        default_factory=list,
        description="Locations sharing this limit when the row is not tied to one region or zone",
    )
    dimensions: dict[str, str] = Field(
        default_factory=dict, description="Service-specific dimensions, excluding region and zone"
    )
    refresh_interval: str | None = Field(
        default=None, description="Reset interval for rate quotas, e.g., 'minute' or 'day'"
    )
    has_finite_limit: bool = Field(
        default=True, description="False when the quota is unlimited or reports no limit"
    )
    limit: float = Field(ge=0, description="Maximum allowed value")
    usage: float = Field(ge=0, description="Current usage value")
    unit: str = Field(description="Unit of measurement, e.g., '1' for count")
    is_adjustable: bool = Field(
        default=True,
        description="True for adjustable quotas, False for system limits",
    )

    @computed_field
    @property
    def limit_type(self) -> Literal["Quota", "System limit"]:
        """Return the limit type for display purposes."""
        return "Quota" if self.is_adjustable else "System limit"

    @computed_field
    @property
    def usage_percent(self) -> float:
        """Calculate usage as a percentage of the limit.

        Returns:
            Usage percentage, which can exceed 100. Any usage of a zero limit is 100;
            unlimited quotas are always 0.
        """
        return _percent_of_limit(self.usage, self.limit, self.has_finite_limit)

    @computed_field
    @property
    def location(self) -> str:
        """Describe where the row applies, for display."""
        if self.region:
            return self.region
        if self.scope == "global":
            return "global"
        if self.applicable_locations:
            return f"other locations ({len(self.applicable_locations)})"
        return self.scope

    def at_location(self, location: str, **updates: Any) -> Self:
        """Return a copy of a multi-location row narrowed to one region or zone."""
        return self.model_copy(update={"region": location, "applicable_locations": [], **updates})

    @computed_field
    @property
    def available(self) -> float:
        """Calculate remaining available quota.

        Returns:
            Remaining quota (limit - usage).
        """
        return max(0, self.limit - self.usage)


class AlertEvent(BaseModel):
    """Alert event to publish to Pub/Sub when quota exceeds threshold.

    Contains all information needed for downstream alert processing.
    """

    quota_id: str = Field(description="Reference to the quota")
    project_id: str = Field(description="GCP project ID")
    service: str = Field(description="Service name")
    quota_name: str = Field(description="Human-readable quota name")
    location: str = Field(default="global", description="Region, zone, or 'global'")
    severity: Literal["warning", "critical"] = Field(description="Alert severity level")
    usage_percent: float = Field(ge=0, description="Usage percentage; can exceed 100")
    threshold: float = Field(ge=0, le=100, description="Threshold that was exceeded")
    limit: float = Field(ge=0, description="Quota limit")
    usage: float = Field(ge=0, description="Current usage")
    message: str = Field(description="Human-readable alert message")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="When the alert was generated",
    )

    @classmethod
    def from_quota(
        cls,
        quota: QuotaInfo,
        severity: Literal["warning", "critical"],
        threshold: float,
    ) -> "AlertEvent":
        """Create an AlertEvent from a QuotaInfo instance.

        Args:
            quota: The quota that triggered the alert.
            severity: Alert severity level.
            threshold: The threshold percentage that was exceeded.

        Returns:
            New AlertEvent instance.
        """
        return cls(
            quota_id=quota.quota_id,
            project_id=quota.project_id,
            service=quota.service,
            quota_name=quota.name,
            location=quota.location,
            severity=severity,
            usage_percent=quota.usage_percent,
            threshold=threshold,
            limit=quota.limit,
            usage=quota.usage,
            message=(
                f"{severity.upper()}: {quota.name} ({quota.location}) in {quota.project_id} "
                f"at {quota.usage_percent:.1f}% (threshold: {threshold}%)"
            ),
        )

    @classmethod
    def from_simulated_quota(
        cls,
        simulated_quota: "SimulatedQuotaInfo",
        severity: Literal["warning", "critical"],
        threshold: float,
    ) -> "AlertEvent":
        """Create an AlertEvent from a SimulatedQuotaInfo instance.

        Args:
            simulated_quota: The simulated quota that triggered the alert.
            severity: Alert severity level.
            threshold: The threshold percentage that was exceeded.

        Returns:
            New AlertEvent instance.
        """
        return cls(
            quota_id=simulated_quota.quota_id,
            project_id=simulated_quota.project_id,
            service=simulated_quota.service,
            quota_name=simulated_quota.name,
            location=simulated_quota.location,
            severity=severity,
            usage_percent=simulated_quota.projected_usage_percent,
            threshold=threshold,
            limit=simulated_quota.limit,
            usage=simulated_quota.projected_usage,
            message=(
                f"{severity.upper()} (SIMULATED): {simulated_quota.name} "
                f"({simulated_quota.location}) "
                f"in {simulated_quota.project_id} "
                f"at {simulated_quota.projected_usage_percent:.1f}% projected "
                f"(threshold: {threshold}%)"
            ),
        )


class ThresholdConfig(BaseModel):
    """Configuration for alert thresholds.

    Defines warning and critical thresholds for quota monitoring.
    """

    warning: float = Field(default=70.0, ge=0, le=100, description="Warning threshold %")
    critical: float = Field(default=90.0, ge=0, le=100, description="Critical threshold %")
    cooldown_minutes: int = Field(
        default=60, ge=0, description="Minimum minutes between alerts for same quota"
    )

    def get_severity(self, usage_percent: float) -> Literal["warning", "critical"] | None:
        """Determine severity level based on usage percentage.

        Args:
            usage_percent: Current usage as a percentage.

        Returns:
            Severity level or None if below warning threshold.
        """
        if usage_percent >= self.critical:
            return "critical"
        if usage_percent >= self.warning:
            return "warning"
        return None


class QuotaCostTemplate(BaseModel):
    """Represents the parsed structure of a quota cost template."""

    resources: dict[str, float] = Field(
        description="Dictionary mapping a quota/metric identifier to its numerical cost",
    )


class SimulatedQuotaInfo(QuotaInfo):
    """Extends QuotaInfo with projected usage after simulating a deployment."""

    projected_usage: float = Field(ge=0, description="The calculated total projected usage")

    @computed_field
    @property
    def projected_usage_percent(self) -> float:
        """Calculate projected usage as a percentage of the limit."""
        return _percent_of_limit(self.projected_usage, self.limit, self.has_finite_limit)
