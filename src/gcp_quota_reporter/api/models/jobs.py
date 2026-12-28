"""Request/response models for job status endpoints."""

from typing import Literal

from pydantic import BaseModel, Field

JobStatus = Literal["PENDING", "RUNNING", "COMPLETED", "FAILED"]


class JobResponse(BaseModel):
    job_id: str = Field(description="Unique identifier for the job")
    status: JobStatus = Field(description="Job execution status")
    result: dict[str, float] | None = Field(default=None, description="The discovered quota costs")
    error: str | None = Field(default=None, description="Error message if FAILED")
