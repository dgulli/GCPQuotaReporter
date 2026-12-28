"""Tests for monitoring.py, using real Cloud Monitoring message types."""

from unittest.mock import MagicMock, patch

import pytest
from google.cloud import monitoring_v3

from gcp_quota_reporter.monitoring import QuotaUsage, QuotaUsageMonitor, parse_refresh_interval

CPUS = "compute.googleapis.com/cpus"
REQUESTS = "run.googleapis.com/requests"
Aligner = monitoring_v3.Aggregation.Aligner
Reducer = monitoring_v3.Aggregation.Reducer


@pytest.fixture
def monitor() -> QuotaUsageMonitor:
    with patch("gcp_quota_reporter.monitoring.monitoring_v3.MetricServiceClient"):
        return QuotaUsageMonitor("test-project")


def _series(metric: str, *values: float, location: str | None = None) -> monitoring_v3.TimeSeries:
    return monitoring_v3.TimeSeries(
        metric={"type": "t", "labels": {"quota_metric": metric} if metric else {}},
        resource={
            "type": "consumer_quota",
            "labels": {"location": location} if location else {},
        },
        points=[
            {"value": {"int64_value": v} if isinstance(v, int) else {"double_value": v}}
            for v in values
        ],
    )


def _set_responses(monitor: QuotaUsageMonitor, *responses: list) -> MagicMock:
    monitor._client.list_time_series.side_effect = responses
    return monitor._client.list_time_series


@pytest.mark.parametrize(
    ("interval", "seconds"),
    [
        ("minute", 60),
        ("day", 86400),
        ("10 seconds", 10),
        ("2 hours", 7200),
        ("fortnight", None),
    ],
)
def test_parse_refresh_interval(interval: str, seconds: int | None) -> None:
    assert parse_refresh_interval(interval) == seconds


def test_allocation_usage_is_kept_per_location(monitor: QuotaUsageMonitor) -> None:
    _set_responses(
        monitor,
        [_series(CPUS, 32, location="us-central1"), _series(CPUS, 0, location="us-east1")],
    )
    usage = monitor.get_quota_usage([])
    assert usage.by_location(CPUS, None) == {"us-central1": 32.0, "us-east1": 0.0}


def test_missing_location_is_global_and_doubles_are_read(monitor: QuotaUsageMonitor) -> None:
    _set_responses(monitor, [_series(CPUS, 3.5)])
    assert monitor.get_quota_usage([]).allocation == {CPUS: {"global": 3.5}}


def test_series_without_metric_or_points_are_skipped(monitor: QuotaUsageMonitor) -> None:
    _set_responses(monitor, [_series("", 1), _series(CPUS)])
    assert monitor.get_quota_usage([]).allocation == {}


def test_rate_query_totals_calls_per_window_across_methods(monitor: QuotaUsageMonitor) -> None:
    """Limits are per minute, so usage must be a per-minute total, not a per-second rate."""
    call = _set_responses(monitor, [], [_series(REQUESTS, 120, 540, 60, location="global")])
    usage = monitor.get_quota_usage(["minute"])

    assert usage.by_location(REQUESTS, "minute") == {"global": 540.0}
    aggregation = call.call_args_list[1].kwargs["request"].aggregation
    assert aggregation.alignment_period.seconds == 60
    assert aggregation.per_series_aligner == Aligner.ALIGN_DELTA
    assert aggregation.cross_series_reducer == Reducer.REDUCE_SUM
    assert "metric.label.method" not in aggregation.group_by_fields


def test_per_day_limits_use_a_full_day_window(monitor: QuotaUsageMonitor) -> None:
    call = _set_responses(monitor, [], [_series(REQUESTS, 10)], [_series(REQUESTS, 9000)])
    usage = monitor.get_quota_usage({"minute", "day"})

    assert usage.by_location(REQUESTS, "minute") == {"global": 10.0}
    assert usage.by_location(REQUESTS, "day") == {"global": 9000.0}
    request = call.call_args_list[2].kwargs["request"]
    assert request.aggregation.alignment_period.total_seconds() == 86400
    window = request.interval.end_time - request.interval.start_time
    assert window.total_seconds() == 86400


def test_sub_minute_limits_are_scaled_and_unknown_intervals_ignored() -> None:
    usage = QuotaUsage(rate={60: {REQUESTS: {"global": 600.0}}})
    assert usage.by_location(REQUESTS, "10 seconds") == {"global": 100.0}
    assert usage.by_location(REQUESTS, "fortnight") == {}


def test_api_errors_propagate(monitor: QuotaUsageMonitor) -> None:
    monitor._client.list_time_series.side_effect = RuntimeError("quota exceeded")
    with pytest.raises(RuntimeError, match="quota exceeded"):
        monitor.get_quota_usage()
