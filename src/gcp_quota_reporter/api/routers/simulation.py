"""Simulation orchestrator applying quota cost templates and threshold checks."""

from fastapi import APIRouter, Depends, HTTPException, status

from gcp_quota_reporter.api.adapters import simulated_quota_to_metric
from gcp_quota_reporter.api.dependencies import verify_token
from gcp_quota_reporter.api.models.simulation import SimulationRequest, SimulationResponse
from gcp_quota_reporter.client import QuotaClientError, get_quotas_for_projects
from gcp_quota_reporter.models import QuotaCostTemplate, QuotaInfo, ThresholdConfig
from gcp_quota_reporter.simulator import find_unmatched_keys, simulate_quotas

router = APIRouter(
    prefix="/api/v1/simulate", tags=["Simulation"], dependencies=[Depends(verify_token)]
)


@router.post("", response_model=SimulationResponse)
def simulate_deployment(request: SimulationRequest) -> SimulationResponse:
    """Simulate quota impact of deploying resources from a cost template.

    Raises 422 if a regional or zonal cost has no usable target location, and 503 if
    the GCP Cloud Quotas API is unavailable when fetching current quotas.
    """
    # Retrieve current quotas
    try:
        quotas: list[QuotaInfo] = get_quotas_for_projects([request.project_id])
    except QuotaClientError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"GCP quota API unavailable: {e}",
        ) from e

    # Create template
    template = QuotaCostTemplate(resources=request.template)

    # Simulate
    try:
        simulated_quotas = simulate_quotas(
            quotas, template, request.multiplier, region=request.region, zone=request.zone
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    config = ThresholdConfig(warning=request.warning_threshold, critical=request.critical_threshold)
    metrics = [simulated_quota_to_metric(sq, config) for sq in simulated_quotas]
    passed = not any(m.breached_critical for m in metrics)

    return SimulationResponse(
        project_id=request.project_id,
        passed=passed,
        results=metrics,
        unmatched_template_keys=find_unmatched_keys(quotas, template),
    )
