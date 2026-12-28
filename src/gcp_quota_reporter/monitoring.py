"""Cloud Monitoring integration for quota usage metrics."""

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from google.cloud import monitoring_v3

logger = logging.getLogger(__name__)

GLOBAL_LOCATION = "global"

# metric name -> location -> usage
UsageByLocation = dict[str, dict[str, float]]

_INTERVAL_SECONDS = {
    "second": 1,
    "minute": 60,
    "hour": 3600,
    "day": 86400,
    "week": 7 * 86400,
}
_MIN_ALIGNMENT_SECONDS = 60


def parse_refresh_interval(refresh_interval: str) -> int | None:
    """Convert a Cloud Quotas refresh interval ("minute", "10 seconds") to seconds."""
    match = re.fullmatch(r"(?:(\d+)\s+)?([a-z]+?)s?", refresh_interval.strip().lower())
    if not match or match.group(2) not in _INTERVAL_SECONDS:
        return None
    return int(match.group(1) or 1) * _INTERVAL_SECONDS[match.group(2)]


@dataclass
class QuotaUsage:
    """Quota usage per metric and location.

    ``rate`` is keyed by window length in seconds, because one metric can carry both
    per-minute and per-day limits, which need different totals.
    """

    allocation: UsageByLocation = field(default_factory=dict)
    rate: dict[int, UsageByLocation] = field(default_factory=dict)

    def by_location(self, metric: str, refresh_interval: str | None) -> dict[str, float]:
        """Return usage by location for a metric, in the units of the matching limit."""
        if not refresh_interval:
            return self.allocation.get(metric, {})

        seconds = parse_refresh_interval(refresh_interval)
        if seconds is None:
            logger.warning(f"Unsupported refresh interval {refresh_interval!r} for {metric}")
            return {}
        usage = self.rate.get(max(seconds, _MIN_ALIGNMENT_SECONDS), {}).get(metric, {})
        # Monitoring cannot align below one minute; use the average within the peak minute.
        scale = min(seconds / _MIN_ALIGNMENT_SECONDS, 1.0)
        return {location: value * scale for location, value in usage.items()}


class QuotaUsageMonitor:
    """Fetch quota usage metrics from Cloud Monitoring API.

    Uses the serviceruntime.googleapis.com/quota/allocation/usage and
    serviceruntime.googleapis.com/quota/rate/net_usage metrics on the
    consumer_quota monitored resource to retrieve actual quota consumption.
    """

    ALLOCATION_USAGE_METRIC = "serviceruntime.googleapis.com/quota/allocation/usage"
    RATE_USAGE_METRIC = "serviceruntime.googleapis.com/quota/rate/net_usage"

    def __init__(self, project_id: str) -> None:
        """Initialize the usage monitor.

        Args:
            project_id: GCP project ID to query metrics for.
        """
        self.project_id = project_id
        self._client = monitoring_v3.MetricServiceClient()

    def get_quota_usage(
        self,
        refresh_intervals: Iterable[str] = ("minute",),
        allocation_lookback_minutes: int = 1440,
        rate_lookback_minutes: int = 60,
    ) -> QuotaUsage:
        """Get current quota usage from Cloud Monitoring.

        Args:
            refresh_intervals: Cloud Quotas refresh intervals of the rate quotas to measure.
            allocation_lookback_minutes: How far back to look for allocation metrics.
            rate_lookback_minutes: Minimum lookback for rate metrics. The busiest window
                in this period is reported. Longer limits (such as per-day) use the
                total over one trailing window.
        """
        usage = QuotaUsage(
            allocation=self._query_metric(
                self.ALLOCATION_USAGE_METRIC,
                lookback_seconds=allocation_lookback_minutes * 60,
                aggregation=monitoring_v3.Aggregation(
                    alignment_period={"seconds": allocation_lookback_minutes * 60},
                    per_series_aligner=monitoring_v3.Aggregation.Aligner.ALIGN_NEXT_OLDER,
                ),
            )
        )

        windows = {
            max(seconds, _MIN_ALIGNMENT_SECONDS)
            for seconds in map(parse_refresh_interval, refresh_intervals)
            if seconds
        }
        for window in sorted(windows):
            # net_usage is a DELTA metric with one series per API method. Total the calls in
            # each window and sum across methods, so the result is comparable with the limit.
            usage.rate[window] = self._query_metric(
                self.RATE_USAGE_METRIC,
                lookback_seconds=max(rate_lookback_minutes * 60 // window, 1) * window,
                aggregation=monitoring_v3.Aggregation(
                    alignment_period={"seconds": window},
                    per_series_aligner=monitoring_v3.Aggregation.Aligner.ALIGN_DELTA,
                    cross_series_reducer=monitoring_v3.Aggregation.Reducer.REDUCE_SUM,
                    group_by_fields=[
                        "metric.label.quota_metric",
                        "resource.label.project_id",
                        "resource.label.location",
                    ],
                ),
            )

        return usage

    def _query_metric(
        self,
        metric_type: str,
        lookback_seconds: int,
        aggregation: monitoring_v3.Aggregation,
    ) -> UsageByLocation:
        """Query one metric type and return its peak value per quota metric and location."""
        now = datetime.now(UTC)
        start_time = now - timedelta(seconds=lookback_seconds)
        request = monitoring_v3.ListTimeSeriesRequest(
            name=f"projects/{self.project_id}",
            filter=f'metric.type = "{metric_type}"',
            interval=monitoring_v3.TimeInterval(
                end_time={"seconds": int(now.timestamp())},
                start_time={"seconds": int(start_time.timestamp())},
            ),
            view=monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
            aggregation=aggregation,
        )

        results: UsageByLocation = {}
        for time_series in self._client.list_time_series(request=request):
            quota_metric = time_series.metric.labels.get("quota_metric", "")
            if not time_series.points or not quota_metric:
                continue

            value = max(
                float(point.value.int64_value or point.value.double_value)
                for point in time_series.points
            )
            location = time_series.resource.labels.get("location", "") or GLOBAL_LOCATION
            locations = results.setdefault(quota_metric, {})
            locations[location] = max(locations.get(location, 0.0), value)
            logger.debug(f"Got usage: {quota_metric} (location={location}) = {value}")

        return results
