from unittest.mock import patch

from gcp_quota_reporter.client import QuotaClientError
from gcp_quota_reporter.models import QuotaInfo


def test_get_project_quotas_503_on_quota_client_error(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123", "email": "test@example.com"}
    with patch("gcp_quota_reporter.api.routers.quotas.get_quotas_for_projects") as mock_get:
        mock_get.side_effect = QuotaClientError("GCP unavailable")
        response = client.get(
            "/api/v1/quotas/test-project",
            headers={"Authorization": "Bearer valid_token"},
        )
    assert response.status_code == 503
    assert "GCP quota API unavailable" in response.json()["detail"]


def test_get_project_quotas(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123", "email": "test@example.com"}

    mock_quota = QuotaInfo(
        project_id="test-project",
        service="compute.googleapis.com",
        quota_id="CPUS-per-project-region",
        name="CPUs",
        quota_type="allocation",
        scope="regional",
        region="us-central1",
        limit=100.0,
        usage=10.0,
        unit="1",
        is_adjustable=True,
    )

    with patch("gcp_quota_reporter.api.routers.quotas.get_quotas_for_projects") as mock_get_quotas:
        mock_get_quotas.return_value = [mock_quota]

        response = client.get(
            "/api/v1/quotas/test-project", headers={"Authorization": "Bearer valid_token"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["project_id"] == "test-project"
        assert len(data["quotas"]) == 1
        assert data["quotas"][0]["quota_name"] == "CPUs"
        assert data["quotas"][0]["limit"] == 100.0
        assert data["quotas"][0]["usage"] == 10.0
        assert data["quotas"][0]["usage_percent"] == 10.0
