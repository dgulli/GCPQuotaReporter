"""Tests for GKE discovery workflow."""

import re
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from gcp_quota_reporter.models import QuotaInfo
from gcp_quota_reporter.workflows.gke_discovery import (
    DiscoveryError,
    calculate_quota_diff,
    run_gke_discovery,
)


def test_calculate_quota_diff() -> None:
    """Test the quota difference calculation logic."""
    pre_quotas = [
        QuotaInfo(
            project_id="test",
            service="compute.googleapis.com",
            quota_id="CPUS",
            name="CPUs",
            quota_type="allocation",
            scope="global",
            limit=100.0,
            usage=10.0,
            unit="1",
        ),
        QuotaInfo(
            project_id="test",
            service="compute.googleapis.com",
            quota_id="NETWORKS",
            name="Networks",
            quota_type="allocation",
            scope="global",
            limit=10.0,
            usage=1.0,
            unit="1",
        ),
    ]

    post_quotas = [
        QuotaInfo(
            project_id="test",
            service="compute.googleapis.com",
            quota_id="CPUS",
            name="CPUs",
            quota_type="allocation",
            scope="global",
            limit=100.0,
            usage=14.0,  # +4
            unit="1",
        ),
        QuotaInfo(
            project_id="test",
            service="compute.googleapis.com",
            quota_id="NETWORKS",
            name="Networks",
            quota_type="allocation",
            scope="global",
            limit=10.0,
            usage=1.0,  # +0 (should be filtered out)
            unit="1",
        ),
        QuotaInfo(
            project_id="test",
            service="compute.googleapis.com",
            quota_id="SUBNETWORKS",
            name="Subnetworks",
            quota_type="allocation",
            scope="global",
            limit=10.0,
            usage=1.0,  # +1 (new quota)
            unit="1",
        ),
    ]

    diff = calculate_quota_diff(pre_quotas, post_quotas)

    assert len(diff) == 2
    assert diff["compute.googleapis.com/CPUS"] == 4.0
    assert diff["compute.googleapis.com/SUBNETWORKS"] == 1.0
    assert "compute.googleapis.com/NETWORKS" not in diff


def _cpus(usage: float, region: str = "us-central1", **overrides) -> QuotaInfo:
    fields = {
        "project_id": "test-project",
        "service": "compute",
        "quota_id": "CPUS",
        "name": "CPUs",
        "quota_type": "allocation",
        "scope": "regional",
        "region": region,
        "limit": 100.0,
        "usage": usage,
        "unit": "1",
    }
    return QuotaInfo(**{**fields, **overrides})


def test_calculate_quota_diff_totals_regions_and_ignores_rates() -> None:
    pre = [_cpus(10), _cpus(0, "us-east1"), _cpus(5, quota_id="CALLS", quota_type="rate")]
    post = [_cpus(22), _cpus(0, "us-east1"), _cpus(9, quota_id="CALLS", quota_type="rate")]
    assert calculate_quota_diff(pre, post) == {"compute/CPUS": 12.0}


@pytest.fixture
def mock_run():
    """Mock gcloud, and replace the clock with one that only sleeping advances."""
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    module = "gcp_quota_reporter.workflows.gke_discovery"
    with (
        patch(f"{module}.time.sleep", side_effect=sleep),
        patch(f"{module}.time.monotonic", side_effect=lambda: clock[0]),
        patch(f"{module}.subprocess.run") as run,
    ):
        yield run


def _run(get_quotas, **overrides) -> dict[str, float]:
    arguments = {
        "project_id": "test-project",
        "zone": "us-central1-a",
        "cluster_name": "test-cluster",
        "machine_type": "n4-standard-2",
        "num_nodes": 2,
    }
    return run_gke_discovery(**{**arguments, **overrides}, get_quotas_func=get_quotas)


def test_waits_for_delayed_usage_and_cleans_up(mock_run: MagicMock) -> None:
    readings = [10, 10, 10, 12, 14, 14, 14, 14, 14]
    get_quotas = MagicMock(side_effect=[[_cpus(r)] for r in readings])

    assert _run(get_quotas) == {"compute/CPUS": 4.0}

    assert get_quotas.call_count == len(readings)
    create, delete = (call.args[0] for call in mock_run.call_args_list)
    assert create[3] == "create"
    assert "n4-standard-2" in create
    assert delete[3] == "delete"
    assert create[4] == delete[4]


def test_no_visible_usage_change_is_an_error(mock_run: MagicMock) -> None:
    with pytest.raises(DiscoveryError, match="No quota usage change"):
        _run(lambda _: [_cpus(10)], settle_timeout_seconds=300)
    assert mock_run.call_args.args[0][3] == "delete"


def test_unsettled_usage_returns_latest_diff_at_timeout(mock_run: MagicMock) -> None:
    counter = iter(range(100))
    diff = _run(lambda _: [_cpus(next(counter))], settle_timeout_seconds=300)
    assert diff == {"compute/CPUS": 5.0}


def test_never_deletes_a_cluster_with_the_requested_name(mock_run: MagicMock) -> None:
    """A user's existing cluster must survive, even when creation fails."""
    create_error = subprocess.CalledProcessError(1, "create")
    mock_run.side_effect = [create_error, subprocess.CalledProcessError(1, "delete")]

    with pytest.raises(subprocess.CalledProcessError) as raised:
        _run(lambda _: [], cluster_name="prod")

    assert raised.value is create_error  # not masked by the cleanup failure
    create, delete = (call.args[0] for call in mock_run.call_args_list)
    assert re.fullmatch(r"prod-[0-9a-f]{8}", create[4])
    assert delete[4] == create[4]


def test_failed_cleanup_after_success_is_raised(mock_run: MagicMock) -> None:
    mock_run.side_effect = [MagicMock(), subprocess.TimeoutExpired("delete", 600)]
    readings = iter([0] + [4] * 5)
    with pytest.raises(subprocess.TimeoutExpired):
        _run(lambda _: [_cpus(next(readings))])


@pytest.mark.parametrize(
    "override",
    [
        {"cluster_name": "--flags-file=x"},
        {"cluster_name": "ok\n"},
        {"project_id": "-p"},
        {"zone": "--async"},
        {"machine_type": "-m"},
        {"num_nodes": 0},
    ],
)
def test_rejects_malformed_arguments(mock_run: MagicMock, override: dict) -> None:
    with pytest.raises(ValueError):
        _run(MagicMock(), **override)
    mock_run.assert_not_called()
