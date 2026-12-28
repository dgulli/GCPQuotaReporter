"""Cloud Quotas API client for retrieving quota information."""

import logging
import re
from collections.abc import Iterator
from typing import Literal

from google.api_core.exceptions import ResourceExhausted, ServiceUnavailable, TooManyRequests
from google.cloud import cloudquotas_v1, service_usage_v1
from tenacity import (
    RetryError,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from gcp_quota_reporter.models import QuotaInfo
from gcp_quota_reporter.monitoring import GLOBAL_LOCATION, QuotaUsage, QuotaUsageMonitor

_RETRYABLE_GCP_ERRORS = (ResourceExhausted, TooManyRequests, ServiceUnavailable)

GCP_RETRY = retry(
    wait=wait_exponential(multiplier=1, min=2, max=10),
    stop=stop_after_attempt(5),
    retry=retry_if_exception_type(_RETRYABLE_GCP_ERRORS),
)


class QuotaClientError(Exception):
    """Exception raised for errors during quota retrieval."""


logger = logging.getLogger(__name__)

_ZONE_PATTERN = re.compile(r"[a-z]+(?:-[a-z]+)+[0-9]+-[a-z][a-z0-9]*")


class QuotaClient:
    """Client for the Cloud Quotas API.

    Retrieves quota information for projects, folders, or organizations.
    Authentication is handled via Application Default Credentials (gcloud auth).
    """

    def __init__(self) -> None:
        """Initialize the Cloud Quotas client."""
        self._client = cloudquotas_v1.CloudQuotasClient()

    def list_quotas_for_project(
        self,
        project_id: str,
        service_filter: str | None = None,
        location: str = "global",
    ) -> Iterator[QuotaInfo]:
        """Yield QuotaInfo for all (or service-filtered) quotas in a project."""
        parent = f"projects/{project_id}/locations/{location}"
        logger.info(f"Fetching quotas for: {parent}")

        if service_filter:
            yield from self._list_quotas_for_service(parent, service_filter, project_id)
        else:
            yield from self._list_all_quotas(parent, project_id)

    def _list_quotas_for_service(
        self,
        parent: str,
        service: str,
        project_id: str,
    ) -> Iterator[QuotaInfo]:
        """List quotas for a specific service."""
        service_parent = f"{parent}/services/{service}"
        request = cloudquotas_v1.ListQuotaInfosRequest(parent=service_parent)

        for quota_info in self._client.list_quota_infos(request=request):
            yield from self._convert_to_models(quota_info, project_id, service)

    def _list_all_quotas(self, parent: str, project_id: str) -> Iterator[QuotaInfo]:
        """List quotas for all enabled services in a project.

        Args:
            parent: Parent resource path.
            project_id: Project ID for the QuotaInfo.

        Yields:
            QuotaInfo instances.
        """
        try:
            client = service_usage_v1.ServiceUsageClient()
            request = service_usage_v1.ListServicesRequest(
                parent=f"projects/{project_id}", filter="state:ENABLED"
            )

            enabled_services = [
                service.config.name for service in client.list_services(request=request)
            ]
        except _RETRYABLE_GCP_ERRORS:
            raise
        except Exception as e:
            logger.warning(f"Failed to fetch active services: {e}")
            raise QuotaClientError(f"Failed to fetch active services for {parent}: {e}") from e

        # Per-service errors are logged and skipped to return partial results.
        # If the service-listing call above fails, QuotaClientError is raised.
        for service in enabled_services:
            try:
                yield from self._list_quotas_for_service(parent, service, project_id)
            except Exception as e:
                logger.warning(f"Skipping {service}: {e}")

    def _convert_to_models(
        self,
        quota_info: cloudquotas_v1.QuotaInfo,
        project_id: str,
        service: str,
    ) -> list[QuotaInfo]:
        """Convert a Cloud Quotas API QuotaInfo into one model per dimensions entry.

        An entry without a region or zone is the default for every location that has no
        entry of its own. It stays a single model listing those ``applicable_locations``.
        """
        common = {
            "project_id": project_id,
            "service": service,
            "quota_id": quota_info.quota_id,
            "metric": quota_info.metric or None,
            "name": quota_info.quota_id,
            "quota_type": self._determine_quota_type(quota_info),
            "refresh_interval": quota_info.refresh_interval or None,
            "usage": 0.0,
            "unit": quota_info.metric_unit or "1",
            "is_adjustable": not quota_info.is_fixed,
        }
        if not quota_info.dimensions_infos:
            return [QuotaInfo(**common, scope="global", limit=0.0, has_finite_limit=False)]

        explicit = {
            (_extra_dimensions(info), _entry_location(info))
            for info in quota_info.dimensions_infos
            if _entry_location(info)
        }
        models: list[QuotaInfo] = []
        for info in quota_info.dimensions_infos:
            region = _entry_location(info)
            extra = _extra_dimensions(info)
            applicable: list[str] = []
            if not region:
                applicable = [
                    location
                    for location in info.applicable_locations
                    if location != GLOBAL_LOCATION and (extra, location) not in explicit
                ]
                if (
                    info.applicable_locations
                    and not applicable
                    and GLOBAL_LOCATION not in (info.applicable_locations)
                ):
                    continue  # every location has its own entry
            limit = float(info.details.value)
            models.append(
                QuotaInfo(
                    **common,
                    scope=self._determine_scope(quota_info, info),
                    region=region,
                    applicable_locations=applicable,
                    dimensions=dict(extra),
                    # -1 means unlimited
                    limit=max(0.0, limit),
                    has_finite_limit=limit >= 0,
                )
            )
        return models

    def _determine_scope(
        self,
        quota_info: cloudquotas_v1.QuotaInfo,
        dimensions_info: cloudquotas_v1.DimensionsInfo,
    ) -> Literal["global", "regional", "zonal"]:
        """Determine geographic scope from the dimensions, or else the locations."""
        names = {*quota_info.dimensions, *dimensions_info.dimensions}
        if "zone" in names:
            return "zonal"
        if "region" in names:
            return "regional"
        locations = [loc for loc in dimensions_info.applicable_locations if loc != GLOBAL_LOCATION]
        if not locations:
            return "global"
        return "zonal" if all(_ZONE_PATTERN.fullmatch(loc) for loc in locations) else "regional"

    def _determine_quota_type(
        self,
        quota_info: cloudquotas_v1.QuotaInfo,
    ) -> Literal["allocation", "rate", "concurrent"]:
        """Determine the quota type using Cloud Quotas v1 metadata."""
        if quota_info.is_concurrent:
            return "concurrent"
        if quota_info.refresh_interval:
            return "rate"
        if quota_info.metric and "rate" in quota_info.metric.lower():
            return "rate"
        return "allocation"


def _entry_location(info: cloudquotas_v1.DimensionsInfo) -> str | None:
    """Return the region or zone a dimensions entry is specific to, if any."""
    return info.dimensions.get("region") or info.dimensions.get("zone") or None


def _extra_dimensions(info: cloudquotas_v1.DimensionsInfo) -> tuple[tuple[str, str], ...]:
    """Return an entry's service-specific dimensions, without region and zone."""
    return tuple(sorted((k, v) for k, v in info.dimensions.items() if k not in {"region", "zone"}))


@GCP_RETRY
def _fetch_quotas_for_project(
    client: QuotaClient,
    project_id: str,
    service_filter: str | None = None,
) -> list[QuotaInfo]:
    """Fetch quotas and usage for a single project, retrying transient GCP errors."""
    project_quotas = list(client.list_quotas_for_project(project_id, service_filter))
    if not project_quotas:
        return []

    try:
        intervals = {q.refresh_interval for q in project_quotas if q.refresh_interval}
        usage = QuotaUsageMonitor(project_id).get_quota_usage(intervals)
    except Exception as e:
        logger.warning(f"Failed to get usage data for {project_id}: {e}")
        raise

    quotas: list[QuotaInfo] = []
    for quota in project_quotas:
        quotas.extend(_apply_usage(quota, usage))
    return quotas


def get_quotas_for_projects(
    project_ids: list[str],
    service_filter: str | None = None,
) -> list[QuotaInfo]:
    """Get quotas for multiple projects with usage data from Cloud Monitoring.

    Args:
        project_ids: List of project IDs.
        service_filter: Optional service filter.

    Returns:
        List of QuotaInfo for all projects.

    Raises:
        QuotaClientError: If quota retrieval or usage fetch fails for any project.
    """
    client = QuotaClient()
    quotas: list[QuotaInfo] = []

    for project_id in project_ids:
        try:
            quotas.extend(_fetch_quotas_for_project(client, project_id, service_filter))
        except QuotaClientError:
            raise
        except RetryError as e:
            cause = e.last_attempt.exception() or e
            raise QuotaClientError(f"Failed to get quotas for {project_id}: {cause}") from e
        except Exception as e:
            raise QuotaClientError(f"Failed to get quotas for {project_id}: {e}") from e

    return quotas


def _apply_usage(quota: QuotaInfo, usage: QuotaUsage) -> list[QuotaInfo]:
    """Attach usage to a quota, matching on its exact metric and location.

    A default entry covering many locations is split: each location with recorded usage
    gets its own row, and the idle locations stay together in one row.
    """
    if not quota.metric:
        logger.warning(f"No usage metric for {quota.service}/{quota.quota_id}")
        return [quota]

    by_location = usage.by_location(quota.metric, quota.refresh_interval)

    if quota.region:
        return [quota.model_copy(update={"usage": by_location.get(quota.region, 0.0)})]

    if quota.scope == "global":
        if quota.refresh_interval:
            # Calls from every location count against a global rate limit.
            value = sum(by_location.values())
        else:
            value = by_location.get(GLOBAL_LOCATION, max(by_location.values(), default=0.0))
        return [quota.model_copy(update={"usage": value})]

    used = [location for location in quota.applicable_locations if by_location.get(location)]
    rows = [quota.at_location(location, usage=by_location[location]) for location in used]
    idle = [location for location in quota.applicable_locations if location not in used]
    if idle or not rows:
        rows.append(quota.model_copy(update={"applicable_locations": idle}))
    return rows
