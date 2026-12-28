"""GKE Quota Discovery Workflow."""

import logging
import re
import subprocess
import time
import uuid
from collections import defaultdict
from collections.abc import Callable

from gcp_quota_reporter.models import QuotaInfo

logger = logging.getLogger(__name__)

# These values become gcloud arguments, so none may start with "-". The patterns are also
# used by the REST request model.
PROJECT_ID_PATTERN = r"^([a-z0-9][a-z0-9.-]*:)?[a-z][a-z0-9-]{4,28}[a-z0-9]$"
ZONE_PATTERN = r"^[a-z]+(-[a-z]+)+[0-9]+-[a-z][a-z0-9]*$"
MACHINE_TYPE_PATTERN = r"^[a-z][a-z0-9-]{0,62}$"
# GKE allows 40 characters; 9 are reserved for the unique suffix.
CLUSTER_NAME_PREFIX_PATTERN = r"^[a-z]([a-z0-9-]{0,29}[a-z0-9])?$"

POLL_INTERVAL_SECONDS = 60
# Monitoring data can lag by several minutes, so require a run of identical readings.
STABLE_READINGS = 5
DEFAULT_SETTLE_TIMEOUT_SECONDS = 1800


class DiscoveryError(Exception):
    """Raised when the workflow cannot produce a usable measurement."""


def _validate_arguments(**arguments: tuple[str, str]) -> None:
    for name, (value, pattern) in arguments.items():
        if not re.fullmatch(pattern.removeprefix("^").removesuffix("$"), value):
            raise ValueError(f"Invalid {name}: {value!r}")


def run_gke_discovery(
    project_id: str,
    zone: str,
    cluster_name: str,
    machine_type: str,
    num_nodes: int,
    get_quotas_func: Callable[[list[str]], list[QuotaInfo]],
    settle_timeout_seconds: int = DEFAULT_SETTLE_TIMEOUT_SECONDS,
) -> dict[str, float]:
    """Orchestrate the creation and deletion of a GKE cluster to measure quota impact.

    A unique suffix is added to the cluster name, so cleanup can only ever delete the
    cluster created by this run.

    Args:
        project_id: Target GCP project.
        zone: Target GCP zone.
        cluster_name: Prefix for the name of the temporary cluster.
        machine_type: Machine type for nodes.
        num_nodes: Number of nodes.
        get_quotas_func: Callable taking a list of project IDs and returning QuotaInfo items.
        settle_timeout_seconds: How long to wait for the usage change to appear and settle.

    Returns:
        A dictionary mapping quota keys to their integer/float differences.

    Raises:
        ValueError: If an argument is malformed.
        DiscoveryError: If no usage change is seen before the timeout.
        subprocess.CalledProcessError: If cluster creation or deletion fails.
        subprocess.TimeoutExpired: If a gcloud command exceeds its timeout.
    """
    _validate_arguments(
        project_id=(project_id, PROJECT_ID_PATTERN),
        zone=(zone, ZONE_PATTERN),
        cluster_name=(cluster_name, CLUSTER_NAME_PREFIX_PATTERN),
        machine_type=(machine_type, MACHINE_TYPE_PATTERN),
    )
    if num_nodes < 1:
        raise ValueError("num_nodes must be at least 1")

    unique_name = f"{cluster_name}-{uuid.uuid4().hex[:8]}"
    logger.info(f"Starting GKE discovery workflow for project {project_id}")

    logger.info("Fetching baseline quotas...")
    baseline = get_quotas_func([project_id])

    cluster_ready = False
    try:
        logger.info(f"Creating GKE cluster {unique_name} in {zone}... (this may take ~10 minutes)")
        _run_gcloud(
            "create",
            unique_name,
            project_id,
            zone,
            ["--machine-type", machine_type, "--num-nodes", str(num_nodes)],
            timeout=1800,
        )
        cluster_ready = True
        logger.info("Cluster creation completed.")
        return _measure_settled_diff(project_id, baseline, get_quotas_func, settle_timeout_seconds)
    finally:
        # A failed create can still leave a partial cluster behind, so always try to delete.
        logger.info(f"Cleaning up: Deleting GKE cluster {unique_name} in {zone}...")
        try:
            _run_gcloud("delete", unique_name, project_id, zone, [], timeout=600)
            logger.info("Cluster deletion completed.")
        except (subprocess.SubprocessError, OSError) as e:
            logger.error(
                f"Failed to delete cluster! Check for and remove {unique_name} "
                f"in {project_id} ({zone}). Error: {e}"
            )
            # After a failed create, let the original error through instead.
            if cluster_ready:
                raise


def _run_gcloud(
    action: str, cluster: str, project_id: str, zone: str, extra: list[str], timeout: int
) -> None:
    command = ["gcloud", "container", "clusters", action, cluster]
    command += ["--project", project_id, "--zone", zone, *extra, "--quiet"]
    subprocess.run(command, check=True, capture_output=False, timeout=timeout)


def _measure_settled_diff(
    project_id: str,
    baseline: list[QuotaInfo],
    get_quotas_func: Callable[[list[str]], list[QuotaInfo]],
    timeout_seconds: int,
) -> dict[str, float]:
    """Poll usage until the difference from the baseline stops changing."""
    logger.info("Waiting for quota usage metrics to reflect the new cluster...")
    deadline = time.monotonic() + timeout_seconds
    previous: dict[str, float] = {}
    readings = 0
    while True:
        time.sleep(POLL_INTERVAL_SECONDS)
        diff = calculate_quota_diff(baseline, get_quotas_func([project_id]))
        readings = readings + 1 if diff == previous else 1
        if diff and readings >= STABLE_READINGS:
            return diff
        previous = diff

        if time.monotonic() >= deadline:
            if not diff:
                raise DiscoveryError(
                    f"No quota usage change appeared within {timeout_seconds} seconds. "
                    "Cloud Monitoring may not have published it yet; use a longer settle timeout."
                )
            logger.warning("Quota usage was still changing at the timeout; costs may be incomplete")
            return diff


def calculate_quota_diff(
    pre_quotas: list[QuotaInfo], post_quotas: list[QuotaInfo]
) -> dict[str, float]:
    """Calculate the difference between two sets of quotas.

    Rate and concurrent quotas are ignored: they measure API traffic, not what a
    deployment holds.

    Args:
        pre_quotas: Quotas before the operation.
        post_quotas: Quotas after the operation.

    Returns:
        Dictionary mapping 'service/quota_id' to the difference in usage, totalled over
        locations. Only includes entries where the difference is not exactly 0.
    """
    diffs: defaultdict[str, float] = defaultdict(float)
    for quotas, sign in ((post_quotas, 1), (pre_quotas, -1)):
        for q in quotas:
            if q.quota_type == "allocation":
                diffs[f"{q.service}/{q.quota_id}"] += sign * q.usage
    return {key: diff for key, diff in diffs.items() if diff != 0}
