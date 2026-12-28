"""Async discovery orchestrator for GCP projects and GKE quota discovery jobs."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from gcp_quota_reporter.api.dependencies import verify_token
from gcp_quota_reporter.api.jobs_store import set_job_state
from gcp_quota_reporter.api.models.discovery import GkeDiscoveryRequest, ProjectListResponse
from gcp_quota_reporter.api.models.jobs import JobResponse
from gcp_quota_reporter.client import get_quotas_for_projects
from gcp_quota_reporter.discovery import ProjectDiscovery
from gcp_quota_reporter.workflows.gke_discovery import run_gke_discovery

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/discovery", tags=["Discovery"], dependencies=[Depends(verify_token)]
)


@router.get("/projects", response_model=ProjectListResponse)
def list_projects(
    org_id: str | None = None,
    folder_id: str | None = None,
    project_ids: Annotated[list[str] | None, Query()] = None,
) -> ProjectListResponse:
    """List GCP projects within an organization, folder, or explicit project list.

    Exactly one of org_id, folder_id, or project_ids must be provided.
    Raises 400 if none or multiple are given, or if the provided ID is non-numeric.
    """
    provided = sum(bool(x) for x in [org_id, folder_id, project_ids])
    if provided == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Must provide exactly one of org_id, folder_id, or project_ids",
        )
    if provided > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide only one of org_id, folder_id, or project_ids",
        )

    discovery = ProjectDiscovery()
    try:
        projects = discovery.list_projects(
            org_id=org_id, folder_id=folder_id, project_ids=project_ids
        )
        return ProjectListResponse(projects=projects)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


def _background_gke_discovery(job_id: str, request: GkeDiscoveryRequest) -> None:
    set_job_state(job_id, "RUNNING")
    try:
        diff = run_gke_discovery(
            project_id=request.project_id,
            zone=request.zone,
            cluster_name=request.cluster_name,
            machine_type=request.machine_type,
            num_nodes=request.num_nodes,
            get_quotas_func=get_quotas_for_projects,
        )
        set_job_state(job_id, "COMPLETED", result=diff)
    except Exception as e:
        logger.error(f"Discovery job {job_id} failed: {e}")
        set_job_state(job_id, "FAILED", error=str(e))


@router.post("/gke", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def trigger_gke_discovery(
    request: GkeDiscoveryRequest, background_tasks: BackgroundTasks
) -> JobResponse:
    """Trigger an asynchronous GKE quota discovery job.

    Returns 202 Accepted with a job_id. Poll GET /api/v1/jobs/{job_id} for status.
    The background task catches all exceptions and stores them in the job state
    (status=FAILED, error=<message>) rather than propagating to the HTTP layer.

    Operational note: On Cloud Run, default request-based billing throttles CPU once
    the HTTP response is sent. Configure instance-based billing (--no-cpu-throttling)
    or offload execution to Cloud Run Jobs before enabling this endpoint in production.
    """
    job_id = str(uuid.uuid4())
    set_job_state(job_id, "PENDING")

    background_tasks.add_task(_background_gke_discovery, job_id, request)

    return JobResponse(job_id=job_id, status="PENDING")
