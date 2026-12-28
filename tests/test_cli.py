"""Tests for CLI commands."""

import csv
import io
import json
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from gcp_quota_reporter.cli import cli
from gcp_quota_reporter.models import QuotaInfo


@pytest.fixture
def cli_runner() -> CliRunner:
    """Create a CLI test runner."""
    return CliRunner()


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
            usage=50.0,
            unit="1",
        ),
    ]


class TestCLI:
    """Tests for CLI commands."""

    def test_cli_version(self, cli_runner: CliRunner) -> None:
        """Test --version flag."""
        result = cli_runner.invoke(cli, ["--version"])
        assert result.exit_code == 0
        assert "0.1.0" in result.output

    def test_cli_help(self, cli_runner: CliRunner) -> None:
        """Test --help flag."""
        result = cli_runner.invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "GCP Quota Reporter" in result.output

    def test_report_requires_scope(self, cli_runner: CliRunner) -> None:
        """Test that report command requires scope."""
        result = cli_runner.invoke(cli, ["report"])
        assert result.exit_code == 2
        assert "Must specify --org, --folder, or --project" in result.output

    def test_check_requires_scope(self, cli_runner: CliRunner) -> None:
        """Test that check command requires scope."""
        result = cli_runner.invoke(cli, ["check"])
        assert result.exit_code == 2
        assert "Must specify --org, --folder, or --project" in result.output

    @patch("gcp_quota_reporter.cli.get_quotas_for_projects")
    @patch("gcp_quota_reporter.cli.ProjectDiscovery")
    def test_report_with_project(
        self,
        mock_discovery_class: MagicMock,
        mock_get_quotas: MagicMock,
        cli_runner: CliRunner,
        sample_quotas: list[QuotaInfo],
    ) -> None:
        """Test report command with explicit project."""
        mock_discovery = MagicMock()
        mock_discovery.list_projects.return_value = ["project-a"]
        mock_discovery_class.return_value = mock_discovery
        mock_get_quotas.return_value = sample_quotas

        result = cli_runner.invoke(cli, ["report", "--project", "project-a"])

        assert result.exit_code == 0
        assert "GCP Quota Report" in result.output
        mock_get_quotas.assert_called_once()

    @patch("gcp_quota_reporter.cli.get_quotas_for_projects")
    @patch("gcp_quota_reporter.cli.ProjectDiscovery")
    def test_report_json_format(
        self,
        mock_discovery_class: MagicMock,
        mock_get_quotas: MagicMock,
        cli_runner: CliRunner,
        sample_quotas: list[QuotaInfo],
    ) -> None:
        """Test report command with JSON format."""
        mock_discovery = MagicMock()
        mock_discovery.list_projects.return_value = ["project-a"]
        mock_discovery_class.return_value = mock_discovery
        mock_get_quotas.return_value = sample_quotas

        result = cli_runner.invoke(cli, ["report", "--project", "project-a", "--format", "json"])

        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert payload["total_quotas"] == 1
        assert payload["quotas"][0]["quota_id"] == "CPUS"

    @patch("gcp_quota_reporter.cli.get_quotas_for_projects")
    @patch("gcp_quota_reporter.cli.ProjectDiscovery")
    def test_report_csv_format_pipeable_stdout(
        self,
        mock_discovery_class: MagicMock,
        mock_get_quotas: MagicMock,
        cli_runner: CliRunner,
        sample_quotas: list[QuotaInfo],
    ) -> None:
        """CSV report stdout contains only valid CSV rows with no status banners."""
        mock_discovery_class.return_value.list_projects.return_value = ["project-a"]
        mock_get_quotas.return_value = sample_quotas

        result = cli_runner.invoke(cli, ["report", "--project", "project-a", "--format", "csv"])

        assert result.exit_code == 0
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        assert len(rows) == 1
        assert rows[0]["project_id"] == "project-a"
        assert rows[0]["quota_id"] == "CPUS"

    @patch("gcp_quota_reporter.cli.get_quotas_for_projects")
    @patch("gcp_quota_reporter.cli.ProjectDiscovery")
    def test_simulate_json_format_pipeable_stdout(
        self,
        mock_discovery_class: MagicMock,
        mock_get_quotas: MagicMock,
        cli_runner: CliRunner,
        sample_quotas: list[QuotaInfo],
    ) -> None:
        """Simulated JSON report stdout is pure JSON while alert summaries go to stderr."""
        mock_discovery_class.return_value.list_projects.return_value = ["project-a"]
        mock_get_quotas.return_value = sample_quotas

        with cli_runner.isolated_filesystem():
            with open("t.yaml", "w") as f:
                f.write("resources: {CPUS: 10}")
            result = cli_runner.invoke(
                cli,
                [
                    "simulate",
                    "--project",
                    "project-a",
                    "--template",
                    "t.yaml",
                    "--region",
                    "us-central1",
                    "--format",
                    "json",
                ],
            )

        assert result.exit_code == 0
        payload = json.loads(result.stdout)
        assert payload["quotas"][0]["projected_usage"] == 60.0

    @patch("gcp_quota_reporter.cli.get_quotas_for_projects")
    @patch("gcp_quota_reporter.cli.ProjectDiscovery")
    def test_check_all_ok(
        self,
        mock_discovery_class: MagicMock,
        mock_get_quotas: MagicMock,
        cli_runner: CliRunner,
        sample_quotas: list[QuotaInfo],
    ) -> None:
        """Test check command when all quotas are OK."""
        mock_discovery = MagicMock()
        mock_discovery.list_projects.return_value = ["project-a"]
        mock_discovery_class.return_value = mock_discovery
        mock_get_quotas.return_value = sample_quotas  # 50% usage

        result = cli_runner.invoke(cli, ["check", "--project", "project-a"])

        assert result.exit_code == 0
        assert "All quotas within thresholds" in result.output

    @patch("gcp_quota_reporter.cli.get_quotas_for_projects")
    @patch("gcp_quota_reporter.cli.ProjectDiscovery")
    def test_check_with_critical(
        self,
        mock_discovery_class: MagicMock,
        mock_get_quotas: MagicMock,
        cli_runner: CliRunner,
    ) -> None:
        """Test check command with critical quota."""
        mock_discovery = MagicMock()
        mock_discovery.list_projects.return_value = ["project-a"]
        mock_discovery_class.return_value = mock_discovery
        mock_get_quotas.return_value = [
            QuotaInfo(
                project_id="project-a",
                service="compute.googleapis.com",
                quota_id="CPUS",
                name="CPUs",
                quota_type="allocation",
                scope="regional",
                limit=100.0,
                usage=95.0,  # Critical
                unit="1",
            ),
        ]

        result = cli_runner.invoke(cli, ["check", "--project", "project-a"])

        assert result.exit_code == 2  # Critical exit code

    def test_list_projects_requires_scope(self, cli_runner: CliRunner) -> None:
        """Test that list-projects requires org or folder."""
        result = cli_runner.invoke(cli, ["list-projects"])
        assert result.exit_code == 2
        assert "Must specify --org or --folder" in result.output

    def test_simulate_requires_scope(self, cli_runner: CliRunner) -> None:
        """Test that simulate command requires scope."""
        with cli_runner.isolated_filesystem():
            with open("t.yaml", "w") as f:
                f.write("resources: {}")
            result = cli_runner.invoke(cli, ["simulate", "--template", "t.yaml"])
        assert result.exit_code == 2
        assert "Must specify --org, --folder, or --project" in result.output

    def test_simulate_requires_template(self, cli_runner: CliRunner) -> None:
        """Test that simulate command requires template."""
        result = cli_runner.invoke(cli, ["simulate", "--project", "test"])
        assert result.exit_code == 2
        assert "Missing option '--template'" in result.output

    @patch("gcp_quota_reporter.cli.simulate_quotas")
    @patch("gcp_quota_reporter.cli.load_template")
    @patch("gcp_quota_reporter.cli.get_quotas_for_projects")
    @patch("gcp_quota_reporter.cli.ProjectDiscovery")
    def test_simulate_success(
        self,
        mock_discovery_class: MagicMock,
        mock_get_quotas: MagicMock,
        mock_load_template: MagicMock,
        mock_simulate_quotas: MagicMock,
        cli_runner: CliRunner,
        sample_quotas: list[QuotaInfo],
    ) -> None:
        """Test simulate command success execution."""
        mock_discovery = MagicMock()
        mock_discovery.list_projects.return_value = ["project-a"]
        mock_discovery_class.return_value = mock_discovery
        mock_get_quotas.return_value = sample_quotas

        mock_template = MagicMock()
        mock_load_template.return_value = mock_template

        from gcp_quota_reporter.models import SimulatedQuotaInfo

        q = sample_quotas[0]
        sim_quota = SimulatedQuotaInfo(
            project_id=q.project_id,
            service=q.service,
            quota_id=q.quota_id,
            name=q.name,
            quota_type=q.quota_type,
            scope=q.scope,
            limit=q.limit,
            usage=q.usage,
            unit=q.unit,
            projected_usage=95.0,
        )
        mock_simulate_quotas.return_value = [sim_quota]

        # Use a dummy file for the template path so click doesn't complain
        with cli_runner.isolated_filesystem():
            with open("dummy.yaml", "w") as f:
                f.write("resources: {}")

            result = cli_runner.invoke(
                cli, ["simulate", "--project", "project-a", "--template", "dummy.yaml"]
            )

        assert result.exit_code == 2  # 95% is critical
        mock_load_template.assert_called_once()
        mock_simulate_quotas.assert_called_once()

    @pytest.mark.parametrize(
        ("args", "exit_code", "message"),
        [
            (["--region", "us-east1"], 2, "'TYPO' matches no quota"),
            ([], 2, "specify the target region"),
        ],
    )
    @patch("gcp_quota_reporter.cli.get_quotas_for_projects")
    @patch("gcp_quota_reporter.cli.ProjectDiscovery")
    def test_simulate_region_and_unmatched_keys(
        self,
        mock_discovery_class: MagicMock,
        mock_get_quotas: MagicMock,
        cli_runner: CliRunner,
        sample_quotas: list[QuotaInfo],
        args: list[str],
        exit_code: int,
        message: str,
    ) -> None:
        """A 150% projection reports critical, and unusable template input is reported."""
        mock_discovery_class.return_value.list_projects.return_value = ["project-a"]
        other = sample_quotas[0].model_copy(update={"region": "us-east1"})
        mock_get_quotas.return_value = [*sample_quotas, other]

        with cli_runner.isolated_filesystem():
            with open("t.yaml", "w") as f:
                f.write("resources: {CPUS: 100, TYPO: 1}")
            result = cli_runner.invoke(
                cli, ["simulate", "--project", "project-a", "--template", "t.yaml", *args]
            )

        assert result.exit_code == exit_code
        assert message in result.output
        assert ("150.0%" in result.output) == bool(args)

    @patch("gcp_quota_reporter.workflows.gke_discovery.run_gke_discovery")
    def test_discover_gke_success(
        self,
        mock_run_discovery: MagicMock,
        cli_runner: CliRunner,
    ) -> None:
        """Test discover gke command success execution."""
        mock_run_discovery.return_value = {"compute.googleapis.com/CPUS": 4.0}

        with cli_runner.isolated_filesystem():
            result = cli_runner.invoke(
                cli, ["discover", "gke", "--project", "test-project", "--out", "out.yaml"]
            )

            assert result.exit_code == 0
            assert "Discovery complete" in result.output
            mock_run_discovery.assert_called_once()

            # verify yaml content
            with open("out.yaml") as f:
                content = f.read()
                assert "resources:" in content
                assert "compute.googleapis.com/CPUS: 4.0" in content
