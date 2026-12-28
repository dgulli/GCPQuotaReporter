"""Tests for api/adapters.py adapter functions."""

from gcp_quota_reporter.api.adapters import (
    quota_to_metric,
    simulated_quota_to_metric,
)
from gcp_quota_reporter.models import QuotaInfo, SimulatedQuotaInfo, ThresholdConfig


def _make_quota_info(**kwargs) -> QuotaInfo:
    defaults = {
        "project_id": "proj",
        "service": "compute.googleapis.com",
        "quota_id": "FIREWALLS-per-project",
        "name": "firewalls",
        "quota_type": "allocation",
        "scope": "global",
        "region": None,
        "limit": 100.0,
        "usage": 50.0,
        "unit": "1",
        "is_adjustable": True,
    }
    return QuotaInfo(**{**defaults, **kwargs})


def _make_simulated(**kwargs) -> SimulatedQuotaInfo:
    defaults = {
        "project_id": "proj",
        "service": "compute.googleapis.com",
        "quota_id": "FIREWALLS-per-project",
        "name": "firewalls",
        "quota_type": "allocation",
        "scope": "global",
        "region": None,
        "limit": 100.0,
        "usage": 50.0,
        "unit": "1",
        "is_adjustable": True,
        "projected_usage": 75.0,
    }
    return SimulatedQuotaInfo(**{**defaults, **kwargs})


class TestQuotaToMetric:
    def test_maps_fields(self) -> None:
        q = _make_quota_info(limit=200.0, usage=80.0)
        m = quota_to_metric(q)
        assert m.quota_name == "firewalls"
        assert m.limit == 200.0
        assert m.usage == 80.0
        assert m.usage_percent == 40.0

    def test_zero_limit_gives_zero_usage_percent(self) -> None:
        q = _make_quota_info(limit=0.0, usage=0.0)
        m = quota_to_metric(q)
        assert m.usage_percent == 0.0


class TestSimulatedQuotaToMetric:
    def test_below_warning_not_breached(self) -> None:
        sq = _make_simulated(limit=100.0, usage=10.0, projected_usage=30.0)
        cfg = ThresholdConfig(warning=70.0, critical=90.0)
        m = simulated_quota_to_metric(sq, cfg)
        assert m.breached_warning is False
        assert m.breached_critical is False
        assert m.projected_usage_percent == 30.0

    def test_above_warning_but_below_critical(self) -> None:
        sq = _make_simulated(limit=100.0, usage=50.0, projected_usage=75.0)
        cfg = ThresholdConfig(warning=70.0, critical=90.0)
        m = simulated_quota_to_metric(sq, cfg)
        assert m.breached_warning is True
        assert m.breached_critical is False

    def test_above_critical(self) -> None:
        sq = _make_simulated(limit=100.0, usage=80.0, projected_usage=95.0)
        cfg = ThresholdConfig(warning=70.0, critical=90.0)
        m = simulated_quota_to_metric(sq, cfg)
        assert m.breached_warning is True
        assert m.breached_critical is True

    def test_maps_usage_fields(self) -> None:
        sq = _make_simulated(limit=200.0, usage=40.0, projected_usage=80.0)
        cfg = ThresholdConfig(warning=70.0, critical=90.0)
        m = simulated_quota_to_metric(sq, cfg)
        assert m.quota_name == "firewalls"
        assert m.baseline_usage == 40.0
        assert m.projected_usage == 80.0
        assert m.limit == 200.0
