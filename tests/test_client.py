"""Tests for client.py helper functions and QuotaClient."""

from unittest.mock import MagicMock, patch

import pytest
from google.cloud import cloudquotas_v1

from gcp_quota_reporter.client import (
    QuotaClient,
    QuotaClientError,
    _apply_usage,
    get_quotas_for_projects,
)
from gcp_quota_reporter.models import QuotaInfo
from gcp_quota_reporter.monitoring import QuotaUsage

CPUS = "compute.googleapis.com/cpus"


def _make_quota(quota_id: str, **overrides) -> QuotaInfo:
    fields = {
        "project_id": "test-project",
        "service": "compute.googleapis.com",
        "quota_id": quota_id,
        "name": quota_id,
        "quota_type": "allocation",
        "scope": "global",
        "limit": 100.0,
        "usage": 0.0,
        "unit": "1",
    }
    return QuotaInfo(**{**fields, **overrides})


def _usages(rows: list[QuotaInfo]) -> dict[str, float]:
    return {row.location: row.usage for row in rows}


class TestApplyUsage:
    def test_regional_quota_uses_only_its_own_region(self) -> None:
        usage = QuotaUsage(allocation={CPUS: {"us-central1": 95.0}})
        busy = _make_quota("CPUS", metric=CPUS, scope="regional", region="us-central1")
        idle = _make_quota("CPUS", metric=CPUS, scope="regional", region="europe-west1")
        assert _usages(_apply_usage(busy, usage)) == {"us-central1": 95.0}
        assert _usages(_apply_usage(idle, usage)) == {"europe-west1": 0.0}

    def test_does_not_borrow_usage_from_a_similar_metric(self) -> None:
        usage = QuotaUsage(allocation={"compute.googleapis.com/networks": {"global": 14.0}})
        quota = _make_quota(
            "NETWORK-FIREWALL-POLICIES-per-project",
            metric="compute.googleapis.com/network_firewall_policies",
        )
        assert _apply_usage(quota, usage)[0].usage == 0.0

    def test_default_entry_splits_out_locations_in_use(self) -> None:
        usage = QuotaUsage(allocation={CPUS: {"us-east1": 20.0, "us-central1": 90.0}})
        quota = _make_quota(
            "CPUS",
            metric=CPUS,
            scope="regional",
            applicable_locations=["asia-east1", "us-east1", "us-west1"],
        )
        rows = _apply_usage(quota, usage)
        # us-central1 has an entry of its own, so this default does not cover it
        assert _usages(rows) == {"us-east1": 20.0, "other locations (2)": 0.0}

    def test_global_rate_quota_totals_all_locations(self) -> None:
        metric = "run.googleapis.com/requests"
        usage = QuotaUsage(rate={60: {metric: {"us-central1": 30.0, "us-east1": 40.0}}})
        quota = _make_quota("R", metric=metric, quota_type="rate", refresh_interval="minute")
        assert _apply_usage(quota, usage)[0].usage == 70.0

    def test_global_allocation_quota_prefers_global_series(self) -> None:
        usage = QuotaUsage(allocation={CPUS: {"global": 5.0, "us-east1": 3.0}})
        assert _apply_usage(_make_quota("CPUS", metric=CPUS), usage)[0].usage == 5.0

    def test_quota_without_metric_is_unchanged(self) -> None:
        quota = _make_quota("CPUS")
        assert _apply_usage(quota, QuotaUsage()) == [quota]


def _make_raw_quota_info(
    quota_id: str = "FIREWALLS-per-project",
    service: str = "compute.googleapis.com",
    **overrides,
) -> cloudquotas_v1.QuotaInfo:
    fields = {
        "quota_id": quota_id,
        "metric": f"{service}/{quota_id.lower()}",
        "dimensions_infos": [{"details": {"value": 100}, "applicable_locations": ["global"]}],
    }
    return cloudquotas_v1.QuotaInfo({**fields, **overrides})


class TestQuotaClient:
    def _make_client(self) -> QuotaClient:
        """Create a QuotaClient with a mocked GCP API client."""
        with patch("gcp_quota_reporter.client.cloudquotas_v1.CloudQuotasClient"):
            return QuotaClient()

    def test_list_quotas_for_project_service_filter(self) -> None:
        client = self._make_client()
        mock_quota = _make_raw_quota_info()

        with patch.object(client._client, "list_quota_infos", return_value=[mock_quota]):
            results = list(
                client.list_quotas_for_project(
                    "test-project", service_filter="compute.googleapis.com"
                )
            )

        assert len(results) == 1
        assert results[0].project_id == "test-project"
        assert results[0].service == "compute.googleapis.com"

    def test_list_quotas_for_service_raises_on_api_error(self) -> None:
        client = self._make_client()
        with (
            patch.object(client._client, "list_quota_infos", side_effect=Exception("API error")),
            pytest.raises(Exception, match="API error"),
        ):
            list(
                client._list_quotas_for_service(
                    "projects/test-project/locations/global",
                    "compute.googleapis.com",
                    "test-project",
                )
            )

    def test_list_all_quotas_raises_quota_client_error_on_service_list_failure(self) -> None:
        client = self._make_client()
        with patch("gcp_quota_reporter.client.service_usage_v1.ServiceUsageClient") as mock_su:
            mock_su.return_value.list_services.side_effect = Exception("auth error")
            with pytest.raises(QuotaClientError, match="Failed to fetch active services"):
                list(
                    client._list_all_quotas(
                        "projects/test-project/locations/global", "test-project"
                    )
                )

    def test_list_all_quotas_skips_failed_service(self) -> None:
        client = self._make_client()
        mock_service = MagicMock()
        mock_service.config.name = "compute.googleapis.com"

        with patch("gcp_quota_reporter.client.service_usage_v1.ServiceUsageClient") as mock_su:
            mock_su.return_value.list_services.return_value = [mock_service]
            with patch.object(
                client._client, "list_quota_infos", side_effect=Exception("quota error")
            ):
                results = list(
                    client._list_all_quotas(
                        "projects/test-project/locations/global", "test-project"
                    )
                )

        assert results == []

    def test_list_all_quotas_returns_partial_results_when_one_service_fails(self) -> None:
        """Partial results are returned when one service fails; others still yield quotas."""
        client = self._make_client()
        ok_service = MagicMock()
        ok_service.config.name = "storage.googleapis.com"
        bad_service = MagicMock()
        bad_service.config.name = "compute.googleapis.com"

        ok_quota = _make_raw_quota_info("BUCKETS-per-project", "storage.googleapis.com")

        def list_quota_infos(request):
            if "compute.googleapis.com" in request.parent:
                raise Exception("permission denied")
            return [ok_quota]

        with patch("gcp_quota_reporter.client.service_usage_v1.ServiceUsageClient") as mock_su:
            mock_su.return_value.list_services.return_value = [ok_service, bad_service]
            with patch.object(client._client, "list_quota_infos", side_effect=list_quota_infos):
                results = list(
                    client._list_all_quotas(
                        "projects/test-project/locations/global", "test-project"
                    )
                )

        assert len(results) == 1
        assert results[0].service == "storage.googleapis.com"


class TestQuotaClientHelpers:
    def _make_client(self) -> QuotaClient:
        with patch("gcp_quota_reporter.client.cloudquotas_v1.CloudQuotasClient"):
            return QuotaClient()

    @pytest.mark.parametrize(
        ("fields", "expected"),
        [
            ({"is_concurrent": True}, "concurrent"),
            ({"refresh_interval": "minute"}, "rate"),
            ({"metric": "compute.googleapis.com/ratequota"}, "rate"),
            ({}, "allocation"),
        ],
    )
    def test_determine_quota_type(self, fields: dict, expected: str) -> None:
        info = _make_raw_quota_info(**fields)
        assert self._make_client()._determine_quota_type(info) == expected

    def _convert(self, **fields) -> list[QuotaInfo]:
        info = _make_raw_quota_info("CPUS-per-project-region", **fields)
        return self._make_client()._convert_to_models(info, "test-project", "s.googleapis.com")

    def test_regional_overrides_and_default_entry(self) -> None:
        override, default = self._convert(
            metric=CPUS,
            metric_unit="1",
            dimensions=["region"],
            dimensions_infos=[
                {
                    "dimensions": {"region": "us-central1"},
                    "details": {"value": 200},
                    "applicable_locations": ["us-central1"],
                },
                {
                    "details": {"value": 24},
                    "applicable_locations": ["us-central1", "us-east1", "asia-east1"],
                },
            ],
        )
        assert (override.region, override.limit, override.metric) == ("us-central1", 200.0, CPUS)
        assert (default.scope, default.region, default.limit) == ("regional", None, 24.0)
        assert default.applicable_locations == ["us-east1", "asia-east1"]

    def test_default_entry_is_dropped_when_every_location_is_overridden(self) -> None:
        rows = self._convert(
            dimensions_infos=[
                {"dimensions": {"region": "us-east1"}, "details": {"value": 5}},
                {"details": {"value": 1}, "applicable_locations": ["us-east1"]},
            ]
        )
        assert [row.region for row in rows] == ["us-east1"]

    def test_scope_from_locations_and_service_specific_dimensions(self) -> None:
        (row,) = self._convert(
            dimensions_infos=[
                {
                    "dimensions": {"vm_family": "A2"},
                    "details": {"value": 8},
                    "applicable_locations": ["us-central1-a", "us-south1-ai1b"],
                }
            ]
        )
        assert row.scope == "zonal"
        assert row.dimensions == {"vm_family": "A2"}

    def test_global_unlimited_and_unreported_limits(self) -> None:
        (limited,) = self._convert()
        (unlimited,) = self._convert(dimensions_infos=[{"details": {"value": -1}}])
        (unreported,) = self._convert(dimensions_infos=[])
        assert (limited.scope, limited.limit, limited.has_finite_limit) == ("global", 100.0, True)
        assert not unlimited.has_finite_limit
        assert not unreported.has_finite_limit

    def test_list_quotas_for_project_no_service_filter_calls_list_all(self) -> None:
        client = self._make_client()
        mock_service = MagicMock()
        mock_service.config.name = "compute.googleapis.com"
        mock_quota = _make_raw_quota_info()
        with patch("gcp_quota_reporter.client.service_usage_v1.ServiceUsageClient") as mock_su:
            mock_su.return_value.list_services.return_value = [mock_service]
            with patch.object(client._client, "list_quota_infos", return_value=[mock_quota]):
                results = list(client.list_quotas_for_project("test-project"))
        assert len(results) == 1


class TestGetQuotasForProjects:
    def test_raises_quota_client_error_on_project_failure(self) -> None:
        with patch("gcp_quota_reporter.client.QuotaClient") as mock_cls:
            mock_cls.return_value.list_quotas_for_project.side_effect = Exception("network error")
            with pytest.raises(QuotaClientError, match="Failed to get quotas"):
                get_quotas_for_projects(["test-project"])

    def test_returns_quotas_with_usage_merged(self) -> None:
        quota = _make_quota("CPUS-per-project", metric=CPUS)
        with patch("gcp_quota_reporter.client.QuotaClient") as mock_cls:
            mock_cls.return_value.list_quotas_for_project.return_value = [quota]
            with patch("gcp_quota_reporter.client.QuotaUsageMonitor") as mock_monitor_cls:
                mock_monitor_cls.return_value.get_quota_usage.return_value = QuotaUsage(
                    allocation={CPUS: {"global": 7.0}}
                )
                results = get_quotas_for_projects(["test-project"])
        assert [r.usage for r in results] == [7.0]

    def test_skips_usage_fetch_when_no_quotas(self) -> None:
        """Usage fetch is skipped when no quotas are returned for a project."""
        with patch("gcp_quota_reporter.client.QuotaClient") as mock_cls:
            mock_cls.return_value.list_quotas_for_project.return_value = []
            with patch("gcp_quota_reporter.client.QuotaUsageMonitor") as mock_monitor_cls:
                result = get_quotas_for_projects(["empty-project"])
        mock_monitor_cls.assert_not_called()
        assert result == []

    def test_raises_on_usage_fetch_failure(self) -> None:
        quota = _make_quota("FIREWALLS-per-project")
        with patch("gcp_quota_reporter.client.QuotaClient") as mock_cls:
            mock_cls.return_value.list_quotas_for_project.return_value = [quota]
            with patch("gcp_quota_reporter.client.QuotaUsageMonitor") as mock_monitor_cls:
                mock_monitor_cls.return_value.get_quota_usage.side_effect = Exception(
                    "monitoring down"
                )
                with pytest.raises(QuotaClientError, match="Failed to get quotas"):
                    get_quotas_for_projects(["test-project"])

    def test_retries_transient_429_and_succeeds(self) -> None:
        """Transient ResourceExhausted errors are retried instead of wrapped immediately."""
        from google.api_core.exceptions import ResourceExhausted

        quota = _make_quota("CPUS-per-project", metric=CPUS)
        usage_ok = QuotaUsage(allocation={CPUS: {"global": 5.0}})

        with (
            patch("tenacity.nap.time.sleep"),
            patch("gcp_quota_reporter.client.QuotaClient") as mock_cls,
            patch("gcp_quota_reporter.client.QuotaUsageMonitor") as mock_monitor_cls,
        ):
            mock_cls.return_value.list_quotas_for_project.return_value = [quota]
            mock_monitor_cls.return_value.get_quota_usage.side_effect = [
                ResourceExhausted("rate limited"),
                usage_ok,
            ]
            results = get_quotas_for_projects(["test-project"])

        assert [r.usage for r in results] == [5.0]
        assert mock_monitor_cls.return_value.get_quota_usage.call_count == 2

    def test_wraps_exhausted_retries_as_quota_client_error(self) -> None:
        """Exhausted retries raise QuotaClientError with the underlying cause."""
        from google.api_core.exceptions import ResourceExhausted

        quota = _make_quota("CPUS-per-project", metric=CPUS)

        with (
            patch("tenacity.nap.time.sleep"),
            patch("gcp_quota_reporter.client.QuotaClient") as mock_cls,
            patch("gcp_quota_reporter.client.QuotaUsageMonitor") as mock_monitor_cls,
        ):
            mock_cls.return_value.list_quotas_for_project.return_value = [quota]
            mock_monitor_cls.return_value.get_quota_usage.side_effect = ResourceExhausted(
                "still rate limited"
            )
            with pytest.raises(QuotaClientError, match="still rate limited"):
                get_quotas_for_projects(["test-project"])

        assert mock_monitor_cls.return_value.get_quota_usage.call_count == 5
