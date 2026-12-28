"""Tests for the QuotaReporter class."""

import json

import pytest

from gcp_quota_reporter.models import QuotaInfo
from gcp_quota_reporter.reporter import QuotaReporter


@pytest.fixture
def sample_quotas() -> list[QuotaInfo]:
    """Create sample quota data for testing."""
    return [
        QuotaInfo(
            project_id="project-a",
            service="compute.googleapis.com",
            quota_id="CPUS",
            name="CPUs per region",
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


class TestQuotaReporter:
    """Tests for QuotaReporter."""

    def test_generate_markdown(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test Markdown report generation."""
        reporter = QuotaReporter(sample_quotas)
        report = reporter.generate(output_format="markdown")

        assert "# GCP Quota Report" in report
        assert "project-a" in report
        assert "project-b" in report
        assert "CPUs per region" in report
        assert "95.0%" in report

    def test_generate_markdown_with_threshold(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test Markdown report with threshold filtering."""
        reporter = QuotaReporter(sample_quotas)
        report = reporter.generate(output_format="markdown", threshold=70.0)

        # Should only include quotas >= 70%
        assert "CPUs per region" in report
        assert "GPUs" in report
        assert "BigQuery slots" not in report

    def test_generate_json(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test JSON report generation."""
        reporter = QuotaReporter(sample_quotas)
        report = reporter.generate(output_format="json")

        data = json.loads(report)
        assert "generated_at" in data
        assert data["total_quotas"] == 3
        assert len(data["quotas"]) == 3

    def test_generate_csv(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test CSV report generation."""
        reporter = QuotaReporter(sample_quotas)
        report = reporter.generate(output_format="csv")

        lines = report.strip().split("\n")
        assert len(lines) == 4  # Header + 3 data rows
        assert "project_id" in lines[0]
        assert "project-a" in lines[1]

    def test_get_quotas_by_severity(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test severity grouping."""
        reporter = QuotaReporter(sample_quotas)
        by_severity = reporter.get_quotas_by_severity()

        assert len(by_severity["critical"]) == 1
        assert by_severity["critical"][0].quota_id == "CPUS"
        assert len(by_severity["warning"]) == 1
        assert by_severity["warning"][0].quota_id == "GPUS"
        assert len(by_severity["ok"]) == 1

    def test_empty_quotas(self) -> None:
        """Test reporter with empty quota list."""
        reporter = QuotaReporter([])
        report = reporter.generate(output_format="markdown")

        assert "# GCP Quota Report" in report
        assert "Total Quotas:** 0" in report

    def test_severity_indicators_in_markdown(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test that severity emoji indicators appear in markdown."""
        reporter = QuotaReporter(sample_quotas)
        report = reporter.generate(output_format="markdown")

        assert "🔴" in report  # Critical
        assert "🟡" in report  # Warning

    def test_generate_simulated_markdown(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test Markdown report generation with SimulatedQuotaInfo."""
        from gcp_quota_reporter.models import SimulatedQuotaInfo

        simulated = [
            SimulatedQuotaInfo(
                **{
                    k: v
                    for k, v in sample_quotas[0].model_dump().items()
                    if k not in {"available", "usage_percent", "limit_type"}
                },
                projected_usage=120.0,
            )
        ]

        reporter = QuotaReporter(simulated)
        report = reporter.generate(output_format="markdown")

        assert "Projected Usage" in report
        assert "120" in report
        assert "120.0%" in report
        assert "🔴" in report

    def test_generate_simulated_json(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test JSON report generation with SimulatedQuotaInfo."""
        from gcp_quota_reporter.models import SimulatedQuotaInfo

        simulated = [
            SimulatedQuotaInfo(
                **{
                    k: v
                    for k, v in sample_quotas[0].model_dump().items()
                    if k not in {"available", "usage_percent", "limit_type"}
                },
                projected_usage=120.0,
            )
        ]

        reporter = QuotaReporter(simulated)
        report = reporter.generate(output_format="json")

        data = json.loads(report)
        assert data["quotas"][0]["projected_usage"] == 120.0
        assert data["quotas"][0]["projected_usage_percent"] == 120.0

    def test_generate_simulated_csv(self, sample_quotas: list[QuotaInfo]) -> None:
        """Test CSV report generation with SimulatedQuotaInfo."""
        from gcp_quota_reporter.models import SimulatedQuotaInfo

        simulated = [
            SimulatedQuotaInfo(
                **{
                    k: v
                    for k, v in sample_quotas[0].model_dump().items()
                    if k not in {"available", "usage_percent", "limit_type"}
                },
                projected_usage=120.0,
            )
        ]

        reporter = QuotaReporter(simulated)
        report = reporter.generate(output_format="csv")

        lines = report.strip().split("\n")
        assert "projected_usage" in lines[0]
        assert "120.0" in lines[1]
