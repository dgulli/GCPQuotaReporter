"""Request/response models for quota retrieval endpoints."""

from pydantic import BaseModel, Field


class QuotaMetric(BaseModel):
    """API response model for a single quota measurement.

    Field names are aligned with QuotaInfo domain model fields for clarity.
    ``usage_percent`` was previously named ``percent_used`` in early prototypes;
    the current name matches the ``QuotaInfo.usage_percent`` computed field.
    """

    quota_name: str = Field(description="The GCP quota display name")
    location: str = Field(description="Region, zone, or 'global'")
    limit: float = Field(description="The maximum allowed limit")
    usage: float = Field(description="The current usage")
    usage_percent: float = Field(description="Percentage of limit consumed")


class QuotaReportResponse(BaseModel):
    project_id: str = Field(description="The GCP project ID")
    quotas: list[QuotaMetric] = Field(description="List of available/used quotas")
