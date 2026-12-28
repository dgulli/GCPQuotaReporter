"""Cross-module integration tests that exercise the real service layer.

These tests mock only the external GCP API calls (network boundary) but run
the actual simulator, adapters, and models to verify the full pipeline.
"""

from unittest.mock import patch

from gcp_quota_reporter.models import QuotaInfo


def _make_cpu_quota(usage: float = 50.0, limit: float = 100.0) -> QuotaInfo:
    return QuotaInfo(
        project_id="test-project",
        service="compute.googleapis.com",
        quota_id="CPUS-per-project-region",
        name="CPUs",
        quota_type="allocation",
        scope="regional",
        region="us-central1",
        limit=limit,
        usage=usage,
        unit="1",
        is_adjustable=True,
    )


class TestSimulationEndToEnd:
    """Simulate endpoint exercises real simulator + adapters + threshold logic."""

    def test_below_warning_threshold_passes(self, client, mock_id_token_verify):
        mock_id_token_verify.return_value = {"sub": "123"}
        with patch("gcp_quota_reporter.api.routers.simulation.get_quotas_for_projects") as mock_get:
            mock_get.return_value = [_make_cpu_quota(usage=10.0, limit=100.0)]
            response = client.post(
                "/api/v1/simulate",
                json={
                    "project_id": "test-project",
                    "multiplier": 1,
                    "template": {"compute.googleapis.com/CPUS-per-project-region": 5.0},
                },
                headers={"Authorization": "Bearer valid_token"},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["passed"] is True
        res = data["results"][0]
        assert res["projected_usage"] == 15.0
        assert res["projected_usage_percent"] == 15.0
        assert res["breached_warning"] is False
        assert res["breached_critical"] is False

    def test_custom_thresholds_respected(self, client, mock_id_token_verify):
        """A custom warning_threshold=50 should flag a 75%-projected quota."""
        mock_id_token_verify.return_value = {"sub": "123"}
        with patch("gcp_quota_reporter.api.routers.simulation.get_quotas_for_projects") as mock_get:
            mock_get.return_value = [_make_cpu_quota(usage=50.0, limit=100.0)]
            response = client.post(
                "/api/v1/simulate",
                json={
                    "project_id": "test-project",
                    "multiplier": 1,
                    "template": {"compute.googleapis.com/CPUS-per-project-region": 25.0},
                    "warning_threshold": 50.0,
                    "critical_threshold": 90.0,
                },
                headers={"Authorization": "Bearer valid_token"},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["passed"] is True  # 75% < 90% critical
        res = data["results"][0]
        assert res["projected_usage"] == 75.0
        assert res["breached_warning"] is True  # 75% >= 50% warning
        assert res["breached_critical"] is False

    def test_503_on_gcp_unavailable(self, client, mock_id_token_verify):
        from gcp_quota_reporter.client import QuotaClientError

        mock_id_token_verify.return_value = {"sub": "123"}
        with patch(
            "gcp_quota_reporter.api.routers.simulation.get_quotas_for_projects",
            side_effect=QuotaClientError("GCP down"),
        ):
            response = client.post(
                "/api/v1/simulate",
                json={"project_id": "test-project", "multiplier": 1, "template": {}},
                headers={"Authorization": "Bearer valid_token"},
            )
        assert response.status_code == 503


class TestDiscoveryValidationContracts:
    """Discovery endpoint validation maps directly to HTTP 400."""

    def test_non_numeric_org_id_returns_400(self, client, mock_id_token_verify):
        mock_id_token_verify.return_value = {"sub": "123"}
        with patch("gcp_quota_reporter.api.routers.discovery.ProjectDiscovery") as mock_cls:
            mock_cls.return_value.list_projects.side_effect = ValueError("org_id must be numeric")
            response = client.get(
                "/api/v1/discovery/projects?org_id=not-a-number",
                headers={"Authorization": "Bearer valid_token"},
            )
        assert response.status_code == 400
        assert "numeric" in response.json()["detail"]

    def test_both_org_and_folder_returns_400(self, client, mock_id_token_verify):
        mock_id_token_verify.return_value = {"sub": "123"}
        response = client.get(
            "/api/v1/discovery/projects?org_id=123&folder_id=456",
            headers={"Authorization": "Bearer valid_token"},
        )
        assert response.status_code == 400
