"""Simulator logic for GCP Quota Reporter."""

__all__ = ["find_unmatched_keys", "load_template", "simulate_quotas"]

import json
import logging
from pathlib import Path

import yaml

from gcp_quota_reporter.models import QuotaCostTemplate, QuotaInfo, SimulatedQuotaInfo

logger = logging.getLogger(__name__)


def load_template(path: str | Path) -> QuotaCostTemplate:
    """Load and parse a quota cost template from YAML or JSON.

    Args:
        path: Path to the template file.

    Returns:
        A validated QuotaCostTemplate object.

    Raises:
        ValueError: If the file is not found or cannot be parsed.
    """
    file_path = Path(path)
    if not file_path.exists():
        raise ValueError(f"Template file not found: {file_path}")

    content = file_path.read_text(encoding="utf-8")

    try:
        if file_path.suffix.lower() == ".json":
            data = json.loads(content)
        else:
            data = yaml.safe_load(content)
            if not isinstance(data, dict):
                raise ValueError("YAML template must be a dictionary")
    except Exception as e:
        raise ValueError(f"Failed to parse template: {e}") from e

    return QuotaCostTemplate(**data)


def _candidate_keys(quota: QuotaInfo) -> list[str]:
    """Return the template keys that identify a quota, most specific first."""
    keys = [f"{quota.service}/{quota.quota_id}", quota.quota_id, quota.name]
    if quota.metric:
        keys.append(quota.metric)
    return [key.lower() for key in keys]


def find_unmatched_keys(quotas: list[QuotaInfo], template: QuotaCostTemplate) -> list[str]:
    """Return template keys that match no quota, and so have no effect on a simulation."""
    known = {key for quota in quotas for key in _candidate_keys(quota)}
    return [key for key in template.resources if key.lower() not in known]


def simulate_quotas(
    quotas: list[QuotaInfo],
    template: QuotaCostTemplate,
    multiplier: int = 1,
    region: str | None = None,
    zone: str | None = None,
) -> list[SimulatedQuotaInfo]:
    """Calculate projected quotas by applying template costs.

    Template keys are matched case-insensitively against ``service/quota_id``,
    ``quota_id``, the quota name, and the quota metric.

    Args:
        quotas: The current list of quotas.
        template: The cost template specifying resource requirements.
        multiplier: Number of units to deploy.
        region: Region to deploy to. Defaults to the region containing ``zone``.
        zone: Zone to deploy to, for zonal quotas.

    Returns:
        List of SimulatedQuotaInfo with projected usage.

    Raises:
        ValueError: If multiplier is negative, or if a regional or zonal cost cannot be
            assigned to a location.
    """
    if multiplier < 0:
        raise ValueError("Multiplier must be greater than or equal to 0")
    if zone and not region:
        region = zone.rsplit("-", 1)[0]

    costs = {key.lower(): cost for key, cost in template.resources.items()}
    groups: dict[tuple[str, str, str], list[QuotaInfo]] = {}
    for quota in quotas:
        groups.setdefault((quota.project_id, quota.service, quota.quota_id), []).append(quota)

    logger.debug(f"Simulating {len(quotas)} quotas with multiplier={multiplier}")
    simulated: list[SimulatedQuotaInfo] = []
    for rows in groups.values():
        matches = (costs[key] for key in _candidate_keys(rows[0]) if key in costs)
        added = next(matches, 0.0) * multiplier
        if not added:
            simulated.extend(_project(row, 0.0) for row in rows)
        elif rows[0].scope == "global":
            simulated.extend(_project(row, added) for row in rows)
        else:
            simulated.extend(_project_at_location(rows, added, region, zone))
    return simulated


def _project(quota: QuotaInfo, added: float) -> SimulatedQuotaInfo:
    fields = {name: getattr(quota, name) for name in QuotaInfo.model_fields}
    return SimulatedQuotaInfo(**fields, projected_usage=max(0.0, quota.usage + added))


def _project_at_location(
    rows: list[QuotaInfo], added: float, region: str | None, zone: str | None
) -> list[SimulatedQuotaInfo]:
    """Apply a cost only to the rows of a quota that cover the target location."""
    key = f"{rows[0].service}/{rows[0].quota_id}"
    option = "zone" if rows[0].scope == "zonal" else "region"
    target = zone if option == "zone" else region
    if target is None:
        locations = {loc for row in rows for loc in (row.region, *row.applicable_locations) if loc}
        if len(locations) > 1:
            raise ValueError(f"{key} is limited per {option}; specify the target {option}")
        target = next(iter(locations), None)

    result: list[SimulatedQuotaInfo] = []
    applied = False
    for row in rows:
        if row.region == target:
            result.append(_project(row, added))
            applied = True
        elif target in row.applicable_locations:
            result.append(_project(row.at_location(target), added))
            others = [loc for loc in row.applicable_locations if loc != target]
            if others:
                rest = row.model_copy(update={"applicable_locations": others})
                result.append(_project(rest, 0.0))
            applied = True
        else:
            result.append(_project(row, 0.0))
    if not applied:
        raise ValueError(f"{key} has no limit for {option} {target!r}")
    return result
