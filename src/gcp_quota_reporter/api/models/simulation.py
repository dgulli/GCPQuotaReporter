"""Request/response models for the quota simulation endpoint."""

from pydantic import BaseModel, Field


class SimulationMetric(BaseModel):
    quota_name: str = Field(description="The GCP quota display name")
    location: str = Field(description="Region, zone, or 'global'")
    baseline_usage: float = Field(description="Usage before simulation")
    projected_usage: float = Field(description="Usage after simulation")
    projected_usage_percent: float = Field(description="Projected usage as a percentage of limit")
    limit: float = Field(description="The maximum allowed limit")
    breached_warning: bool = Field(
        description="True if projected usage exceeds the request warning threshold"
    )
    breached_critical: bool = Field(
        description="True if projected usage exceeds the request critical threshold"
    )


class SimulationRequest(BaseModel):
    project_id: str = Field(description="Target GCP project ID")
    template: dict[str, float] = Field(
        description="JSON object representing quota costs mapping identifier to cost"
    )
    multiplier: int = Field(default=1, description="Number of instances to simulate")
    region: str | None = Field(
        default=None, description="Region to deploy to; required if the template has regional costs"
    )
    zone: str | None = Field(
        default=None, description="Zone to deploy to; required if the template has zonal costs"
    )
    warning_threshold: float = Field(
        default=70.0, description="Warning threshold percentage (0-100)"
    )
    critical_threshold: float = Field(
        default=90.0, description="Critical threshold percentage (0-100)"
    )


class SimulationResponse(BaseModel):
    project_id: str = Field(description="The GCP project ID")
    passed: bool = Field(description="Whether the simulation stayed below critical thresholds")
    results: list[SimulationMetric] = Field(description="The simulated metrics")
    unmatched_template_keys: list[str] = Field(
        description="Template keys that match no quota and were ignored"
    )
