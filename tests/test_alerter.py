"""Tests for QuotaAlerter."""

from unittest.mock import MagicMock, patch

import pytest

from gcp_quota_reporter.alerter import QuotaAlerter, format_alerts_summary
from gcp_quota_reporter.models import AlertEvent, QuotaInfo, SimulatedQuotaInfo, ThresholdConfig


@pytest.fixture
def sample_quotas() -> list[QuotaInfo]:
    """Create sample quota data for testing."""
    return [
        QuotaInfo(
            project_id="project-a",
            service="compute.googleapis.com",
            quota_id="CPUS",
            name="CPUs",
            quota_type="allocation",
            scope="regional",
            region="us-central1",
            limit=100.0,
            usage=95.0,  # 95% - critical
            unit="1",
        ),
        QuotaInfo(
            project_id="project-a",
            service="compute.googleapis.com",
            quota_id="GPUS",
            name="GPUs",
            quota_type="allocation",
            scope="regional",
            region="us-central1",
            limit=8.0,
            usage=6.0,  # 75% - warning
            unit="1",
        ),
        QuotaInfo(
            project_id="project-b",
            service="bigquery.googleapis.com",
            quota_id="SLOTS",
            name="BigQuery slots",
            quota_type="rate",
            scope="global",
            limit=2000.0,
            usage=500.0,  # 25% - ok
            unit="1",
        ),
    ]


class TestQuotaAlerter:
    """Tests for QuotaAlerter."""

    def test_check_quotas_finds_alerts(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test that check_quotas identifies alerts correctly."""
        alerter = QuotaAlerter()
        alerts = alerter.check_quotas(sample_quotas)

        assert len(alerts) == 2  # CPUS (critical) and GPUS (warning)

        critical = [a for a in alerts if a.severity == "critical"]
        warning = [a for a in alerts if a.severity == "warning"]

        assert len(critical) == 1
        assert critical[0].quota_id == "CPUS"
        assert len(warning) == 1
        assert warning[0].quota_id == "GPUS"

    def test_check_quotas_custom_thresholds(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test check_quotas with custom thresholds."""
        config = ThresholdConfig(warning=90.0, critical=95.0)
        alerter = QuotaAlerter(config=config)
        alerts = alerter.check_quotas(sample_quotas)

        # With higher thresholds, only CPUS should trigger (at exactly 95%)
        assert len(alerts) == 1
        assert alerts[0].quota_id == "CPUS"
        assert alerts[0].severity == "critical"

    def test_check_quotas_no_alerts(self) -> None:
        """Test check_quotas when all quotas are below thresholds."""
        quotas = [
            QuotaInfo(
                project_id="test",
                service="test.googleapis.com",
                quota_id="test",
                name="Test",
                quota_type="allocation",
                scope="global",
                limit=100.0,
                usage=50.0,  # 50% - ok
                unit="1",
            ),
        ]

        alerter = QuotaAlerter()
        alerts = alerter.check_quotas(quotas)

        assert len(alerts) == 0

    def test_check_quotas_with_simulated_quota(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test that check_quotas correctly handles SimulatedQuotaInfo."""
        from gcp_quota_reporter.models import SimulatedQuotaInfo

        # Take a quota that is normally OK (25%) and simulate it breaching critical
        base_quota = sample_quotas[2]  # 500 / 2000
        simulated_quota = SimulatedQuotaInfo(
            project_id=base_quota.project_id,
            service=base_quota.service,
            quota_id=base_quota.quota_id,
            name=base_quota.name,
            quota_type=base_quota.quota_type,
            scope=base_quota.scope,
            limit=base_quota.limit,
            usage=base_quota.usage,
            unit=base_quota.unit,
            projected_usage=1900.0,  # 95% - critical
        )

        alerter = QuotaAlerter()
        alerts = alerter.check_quotas([simulated_quota])

        assert len(alerts) == 1
        assert alerts[0].quota_id == "SLOTS"
        assert alerts[0].severity == "critical"
        assert alerts[0].usage_percent == 95.0
        assert "(SIMULATED)" in alerts[0].message

    def test_publish_alerts_no_topic(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test that publish_alerts raises error without topic."""
        alerter = QuotaAlerter()  # No topic configured
        alerts = alerter.check_quotas(sample_quotas)

        with pytest.raises(ValueError, match="No Pub/Sub topic configured"):
            alerter.publish_alerts(alerts)

    @patch("gcp_quota_reporter.alerter.pubsub_v1.PublisherClient")
    def test_publish_alerts_success(
        self, mock_publisher_class: MagicMock, sample_quotas: list[QuotaInfo]
    ) -> None:
        """Test successful alert publishing to Pub/Sub."""
        mock_publisher = MagicMock()
        mock_future = MagicMock()
        mock_future.result.return_value = "message-id-123"
        mock_publisher.publish.return_value = mock_future
        mock_publisher_class.return_value = mock_publisher

        alerter = QuotaAlerter(pubsub_topic="projects/test/topics/alerts")
        alerts = alerter.check_quotas(sample_quotas)

        published = alerter.publish_alerts(alerts)

        assert published == 2
        assert mock_publisher.publish.call_count == 2

    @patch("gcp_quota_reporter.alerter.pubsub_v1.PublisherClient")
    def test_publish_alerts_empty_list(self, mock_publisher_class: MagicMock) -> None:
        """publish_alerts returns 0 immediately for an empty alert list."""
        alerter = QuotaAlerter(pubsub_topic="projects/test/topics/alerts")
        assert alerter.publish_alerts([]) == 0

    @patch("gcp_quota_reporter.alerter.pubsub_v1.PublisherClient")
    def test_publish_alerts_partial_failure(
        self, mock_publisher_class: MagicMock, sample_quotas: list[QuotaInfo]
    ) -> None:
        """publish_alerts counts only successful publishes when some fail."""
        mock_publisher = MagicMock()
        ok_future = MagicMock()
        ok_future.result.return_value = "msg-1"
        fail_future = MagicMock()
        fail_future.result.side_effect = Exception("timeout")
        mock_publisher.publish.side_effect = [ok_future, fail_future]
        mock_publisher_class.return_value = mock_publisher

        alerter = QuotaAlerter(pubsub_topic="projects/test/topics/alerts")
        alerts = alerter.check_quotas(sample_quotas)
        published = alerter.publish_alerts(alerts)
        assert published == 1

    @patch("gcp_quota_reporter.alerter.pubsub_v1.PublisherClient")
    def test_check_and_alert_with_topic(
        self, mock_publisher_class: MagicMock, sample_quotas: list[QuotaInfo]
    ) -> None:
        """check_and_alert publishes when a topic is configured."""
        mock_publisher = MagicMock()
        mock_future = MagicMock()
        mock_future.result.return_value = "msg-id"
        mock_publisher.publish.return_value = mock_future
        mock_publisher_class.return_value = mock_publisher

        alerter = QuotaAlerter(pubsub_topic="projects/test/topics/alerts")
        alerts, published = alerter.check_and_alert(sample_quotas)
        assert len(alerts) == 2
        assert published == 2

    def test_check_and_alert_without_topic(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test check_and_alert when no topic is configured."""
        alerter = QuotaAlerter()  # No topic
        alerts, published = alerter.check_and_alert(sample_quotas)

        assert len(alerts) == 2
        assert published == 0


class TestFormatAlertsSummary:
    """Tests for format_alerts_summary function."""

    def test_format_empty_alerts(self) -> None:
        """Test formatting empty alert list."""
        summary = format_alerts_summary([])
        assert summary == "No alerts generated."

    def test_format_alerts_with_critical(self) -> None:
        """Test formatting alerts with critical issues."""
        alerts = [
            AlertEvent(
                quota_id="CPUS",
                project_id="project-a",
                service="compute.googleapis.com",
                quota_name="CPUs",
                severity="critical",
                usage_percent=95.0,
                threshold=90.0,
                limit=100.0,
                usage=95.0,
                message="Test",
            ),
        ]

        summary = format_alerts_summary(alerts)

        assert "1 critical" in summary
        assert "CRITICAL" in summary
        assert "CPUs" in summary
        assert "95.0%" in summary

    def test_format_alerts_with_warnings(self) -> None:
        """Test formatting alerts with warnings only."""
        alerts = [
            AlertEvent(
                quota_id="GPUS",
                project_id="project-a",
                service="compute.googleapis.com",
                quota_name="GPUs",
                severity="warning",
                usage_percent=75.0,
                threshold=70.0,
                limit=8.0,
                usage=6.0,
                message="Test",
            ),
        ]

        summary = format_alerts_summary(alerts)

        assert "0 critical" in summary
        assert "1 warning" in summary
        assert "WARNING" in summary


def test_usage_over_100_percent_raises_alerts_with_location() -> None:
    """Exceeding a limit is the most important case to report, not an error."""
    fields = {
        "project_id": "p",
        "service": "compute.googleapis.com",
        "quota_id": "CPUS",
        "name": "CPUS",
        "quota_type": "allocation",
        "scope": "regional",
        "region": "us-east1",
        "limit": 100.0,
        "unit": "1",
    }
    quotas = [
        QuotaInfo(**fields, usage=101.0),
        SimulatedQuotaInfo(**fields, usage=50.0, projected_usage=150.0),
    ]
    alerts = QuotaAlerter().check_quotas(quotas)
    assert [(a.severity, a.usage_percent, a.location) for a in alerts] == [
        ("critical", 101.0, "us-east1"),
        ("critical", 150.0, "us-east1"),
    ]
    assert "us-east1" in format_alerts_summary(alerts)
