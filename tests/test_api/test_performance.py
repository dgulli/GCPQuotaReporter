from unittest.mock import patch

from gcp_quota_reporter.models import QuotaInfo


def test_simulation_performance(client, mock_id_token_verify):
    """Validate that the simulation endpoint handles 50 metrics correctly."""
    mock_id_token_verify.return_value = {"sub": "123"}

    with patch(
        "gcp_quota_reporter.api.routers.simulation.get_quotas_for_projects"
    ) as mock_get_quotas:
        mock_get_quotas.return_value = [
            QuotaInfo(
                project_id="test-project",
                service="compute.googleapis.com",
                quota_id="CPUS-per-project-region",
                name="CPUs",
                quota_type="allocation",
                scope="regional",
                region="us-central1",
                limit=100.0,
                usage=50.0,
                unit="1",
                is_adjustable=True,
            )
            for _ in range(50)
        ]

        request_data = {
            "project_id": "test-project",
            "multiplier": 10,
            "template": {"compute.googleapis.com/CPUS": 100},
        }

        response = client.post(
            "/api/v1/simulate",
            json=request_data,
            headers={"Authorization": "Bearer valid_token"},
        )

        assert response.status_code == 200
        assert len(response.json()["results"]) == 50
