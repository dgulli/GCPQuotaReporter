"""Simple quota retrieval pass-through: fetches quotas from GCP and returns them as API metrics."""

from fastapi import APIRouter, Depends, HTTPException, status

from gcp_quota_reporter.api.adapters import quota_to_metric
from gcp_quota_reporter.api.dependencies import verify_token
from gcp_quota_reporter.api.models.quotas import QuotaReportResponse
from gcp_quota_reporter.client import QuotaClientError, get_quotas_for_projects
from gcp_quota_reporter.models import QuotaInfo

router = APIRouter(prefix="/api/v1/quotas", tags=["Quotas"], dependencies=[Depends(verify_token)])


@router.get("/{project_id}", response_model=QuotaReportResponse)
def get_project_quotas(project_id: str) -> QuotaReportResponse:
    """Retrieve quota usage for a GCP project.

    Raises 503 if the GCP Cloud Quotas API is unavailable.
    """
    try:
        quotas: list[QuotaInfo] = get_quotas_for_projects([project_id])
    except QuotaClientError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"GCP quota API unavailable: {e}",
        ) from e

    metrics = [quota_to_metric(q) for q in quotas]

    return QuotaReportResponse(project_id=project_id, quotas=metrics)
