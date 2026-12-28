"""State management delegator: reads job state from the store and maps it to HTTP responses."""

from fastapi import APIRouter, Depends, HTTPException, status

from gcp_quota_reporter.api.dependencies import verify_token
from gcp_quota_reporter.api.jobs_store import JobState, get_job_state
from gcp_quota_reporter.api.models.jobs import JobResponse

router = APIRouter(prefix="/api/v1/jobs", tags=["Jobs"], dependencies=[Depends(verify_token)])


@router.get("/{job_id}", response_model=JobResponse)
def get_job(job_id: str) -> JobResponse:
    """Retrieve the status and result of a background job.

    Raises 404 if no job with the given ID exists. The error field is non-None
    only when status is FAILED; result is non-None only when status is COMPLETED.
    """
    state: JobState | None = get_job_state(job_id)
    if not state:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobResponse(
        job_id=job_id,
        status=state.status,
        result=state.result,
        error=state.error,
    )
