"""Tests for Pydantic models."""

from datetime import datetime

from gcp_quota_reporter.models import AlertEvent, QuotaInfo, ThresholdConfig


class TestQuotaInfo:
    """Tests for QuotaInfo model."""

    def test_create_quota_info(self) -> None:
        """Test creating a valid QuotaInfo instance."""
        quota = QuotaInfo(
            project_id="my-project",
            service="compute.googleapis.com",
            quota_id="CPUS-per-region",
            name="CPUs per region",
            quota_type="allocation",
            scope="regional",
            region="us-central1",
            limit=100.0,
            usage=75.0,
            unit="1",
        )

        assert quota.project_id == "my-project"
        assert quota.service == "compute.googleapis.com"
        assert quota.usage_percent == 75.0
        assert quota.available == 25.0

    def test_usage_percent_calculation(self) -> None:
        """Test usage percentage is calculated correctly."""
        quota = QuotaInfo(
            project_id="test",
            service="test.googleapis.com",
            quota_id="test-quota",
            name="Test Quota",
            quota_type="allocation",
            scope="global",
            limit=200.0,
            usage=50.0,
            unit="1",
        )

        assert quota.usage_percent == 25.0

    def test_usage_percent_zero_limit(self) -> None:
        """Test usage percentage when limit is zero (avoid division by zero)."""
        quota = QuotaInfo(
            project_id="test",
            service="test.googleapis.com",
            quota_id="test-quota",
            name="Test Quota",
            quota_type="allocation",
            scope="global",
            limit=0.0,
            usage=0.0,
            unit="1",
        )

        assert quota.usage_percent == 0.0

    def test_available_calculation(self) -> None:
        """Test available quota is calculated correctly."""
        quota = QuotaInfo(
            project_id="test",
            service="test.googleapis.com",
            quota_id="test-quota",
            name="Test Quota",
            quota_type="rate",
            scope="global",
            limit=1000.0,
            usage=750.0,
            unit="1/min",
        )

        assert quota.available == 250.0

    def test_regional_quota_with_region(self) -> None:
        """Test regional quota includes region field."""
        quota = QuotaInfo(
            project_id="test",
            service="compute.googleapis.com",
            quota_id="GPUS",
            name="GPUs",
            quota_type="allocation",
            scope="regional",
            region="us-east1",
            limit=8.0,
            usage=4.0,
            unit="1",
        )

        assert quota.scope == "regional"
        assert quota.region == "us-east1"


class TestAlertEvent:
    """Tests for AlertEvent model."""

    def test_create_alert_event(self) -> None:
        """Test creating a valid AlertEvent instance."""
        alert = AlertEvent(
            quota_id="test-quota",
            project_id="my-project",
            service="compute.googleapis.com",
            quota_name="CPUs",
            severity="warning",
            usage_percent=75.0,
            threshold=70.0,
            limit=100.0,
            usage=75.0,
            message="WARNING: CPUs at 75%",
        )

        assert alert.severity == "warning"
        assert alert.usage_percent == 75.0

    def test_create_from_quota(self) -> None:
        """Test creating AlertEvent from QuotaInfo."""
        quota = QuotaInfo(
            project_id="my-project",
            service="compute.googleapis.com",
            quota_id="CPUS",
            name="CPUs per region",
            quota_type="allocation",
            scope="regional",
            region="us-central1",
            limit=100.0,
            usage=95.0,
            unit="1",
        )

        alert = AlertEvent.from_quota(quota, severity="critical", threshold=90.0)

        assert alert.quota_id == "CPUS"
        assert alert.project_id == "my-project"
        assert alert.severity == "critical"
        assert alert.usage_percent == 95.0
        assert "CRITICAL" in alert.message
        assert "95.0%" in alert.message

    def test_timestamp_auto_generated(self) -> None:
        """Test that timestamp is automatically generated."""
        alert = AlertEvent(
            quota_id="test",
            project_id="test",
            service="test",
            quota_name="Test",
            severity="warning",
            usage_percent=80.0,
            threshold=70.0,
            limit=100.0,
            usage=80.0,
            message="Test alert",
        )

        assert isinstance(alert.timestamp, datetime)


class TestThresholdConfig:
    """Tests for ThresholdConfig model."""

    def test_default_thresholds(self) -> None:
        """Test default threshold values."""
        config = ThresholdConfig()

        assert config.warning == 70.0
        assert config.critical == 90.0
        assert config.cooldown_minutes == 60

    def test_custom_thresholds(self) -> None:
        """Test custom threshold values."""
        config = ThresholdConfig(warning=50.0, critical=80.0, cooldown_minutes=30)

        assert config.warning == 50.0
        assert config.critical == 80.0

    def test_get_severity_critical(self) -> None:
        """Test get_severity returns critical for high usage."""
        config = ThresholdConfig(warning=70.0, critical=90.0)

        assert config.get_severity(95.0) == "critical"
        assert config.get_severity(90.0) == "critical"

    def test_get_severity_warning(self) -> None:
        """Test get_severity returns warning for medium usage."""
        config = ThresholdConfig(warning=70.0, critical=90.0)

        assert config.get_severity(75.0) == "warning"
        assert config.get_severity(70.0) == "warning"
        assert config.get_severity(89.9) == "warning"

    def test_get_severity_none(self) -> None:
        """Test get_severity returns None for low usage."""
        config = ThresholdConfig(warning=70.0, critical=90.0)

        assert config.get_severity(50.0) is None
        assert config.get_severity(69.9) is None
        assert config.get_severity(0.0) is None


class TestQuotaCostTemplate:
    """Tests for QuotaCostTemplate model."""

    def test_create_template(self) -> None:
        """Test creating a valid QuotaCostTemplate instance."""
        from gcp_quota_reporter.models import QuotaCostTemplate

        template = QuotaCostTemplate(
            resources={
                "compute.googleapis.com/cpus": 150.0,
                "compute.googleapis.com/networks": 1.0,
            }
        )

        assert "compute.googleapis.com/cpus" in template.resources
        assert template.resources["compute.googleapis.com/cpus"] == 150.0


class TestSimulatedQuotaInfo:
    """Tests for SimulatedQuotaInfo model."""

    def test_create_simulated_quota(self) -> None:
        """Test calculating projected usage percent."""
        from gcp_quota_reporter.models import SimulatedQuotaInfo

        quota = QuotaInfo(
            project_id="test-proj",
            service="compute.googleapis.com",
            quota_id="CPUS",
            name="CPUs",
            quota_type="allocation",
            scope="global",
            limit=1000.0,
            usage=500.0,
            unit="1",
        )

        simulated = SimulatedQuotaInfo(
            project_id=quota.project_id,
            service=quota.service,
            quota_id=quota.quota_id,
            name=quota.name,
            quota_type=quota.quota_type,
            scope=quota.scope,
            limit=quota.limit,
            usage=quota.usage,
            unit=quota.unit,
            projected_usage=800.0,
        )

        assert simulated.projected_usage_percent == 80.0
        assert simulated.project_id == "test-proj"
        assert simulated.service == "compute.googleapis.com"
        assert simulated.quota_id == "CPUS"
        assert simulated.name == "CPUs"
        assert simulated.limit == 1000.0
        assert simulated.usage == 500.0

    def test_simulated_quota_zero_limit(self) -> None:
        """Any projected use of a zero limit counts as fully used."""
        from gcp_quota_reporter.models import SimulatedQuotaInfo

        quota = QuotaInfo(
            project_id="test-proj",
            service="compute.googleapis.com",
            quota_id="CPUS",
            name="CPUs",
            quota_type="allocation",
            scope="global",
            limit=0.0,
            usage=0.0,
            unit="1",
        )

        simulated = SimulatedQuotaInfo(
            project_id=quota.project_id,
            service=quota.service,
            quota_id=quota.quota_id,
            name=quota.name,
            quota_type=quota.quota_type,
            scope=quota.scope,
            limit=quota.limit,
            usage=quota.usage,
            unit=quota.unit,
            projected_usage=150.0,
        )

        assert simulated.projected_usage_percent == 100.0
