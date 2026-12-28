"""Request/response models for GKE discovery and project listing endpoints."""

from pydantic import BaseModel, Field

from gcp_quota_reporter.workflows.gke_discovery import (
    CLUSTER_NAME_PREFIX_PATTERN,
    MACHINE_TYPE_PATTERN,
    PROJECT_ID_PATTERN,
    ZONE_PATTERN,
)


class ProjectListResponse(BaseModel):
    projects: list[str] = Field(description="List of accessible project IDs")


class GkeDiscoveryRequest(BaseModel):
    project_id: str = Field(pattern=PROJECT_ID_PATTERN, description="Target GCP project ID")
    zone: str = Field(
        default="us-central1-c", pattern=ZONE_PATTERN, description="GCP zone for the test cluster"
    )
    cluster_name: str = Field(
        default="quota-discovery-test",
        pattern=CLUSTER_NAME_PREFIX_PATTERN,
        description="Name prefix of the temporary GKE cluster; a unique suffix is added",
    )
    machine_type: str = Field(
        default="n1-standard-1",
        pattern=MACHINE_TYPE_PATTERN,
        description="Machine type for cluster nodes",
    )
    num_nodes: int = Field(
        default=1, ge=1, le=10, description="Number of nodes in the test cluster"
    )
