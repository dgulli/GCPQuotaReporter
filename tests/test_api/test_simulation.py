from unittest.mock import patch

from gcp_quota_reporter.models import QuotaInfo


def test_simulate_deployment(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123"}

    mock_quota = QuotaInfo(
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

    with patch(
        "gcp_quota_reporter.api.routers.simulation.get_quotas_for_projects"
    ) as mock_get_quotas:
        mock_get_quotas.return_value = [mock_quota]

        request_data = {
            "project_id": "test-project",
            "multiplier": 2,
            "template": {"compute.googleapis.com/CPUS-per-project-region": 25.0},
        }

        response = client.post(
            "/api/v1/simulate", json=request_data, headers={"Authorization": "Bearer valid_token"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["project_id"] == "test-project"
        assert len(data["results"]) == 1

        # 50.0 + (25.0 * 2) = 100.0 (100% used)
        res = data["results"][0]
        assert res["quota_name"] == "CPUs"
        assert res["baseline_usage"] == 50.0
        assert res["projected_usage"] == 100.0
        assert res["breached_warning"] is True
        assert res["breached_critical"] is True
        assert data["passed"] is False
        assert res["location"] == "us-central1"
        assert data["unmatched_template_keys"] == []


def test_simulate_deployment_region_handling(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123"}
    quota = QuotaInfo(
        project_id="test-project",
        service="compute.googleapis.com",
        quota_id="CPUS-per-project-region",
        name="CPUs",
        quota_type="allocation",
        scope="regional",
        applicable_locations=["us-central1", "us-east1"],
        limit=100.0,
        usage=0.0,
        unit="1",
    )
    body = {"project_id": "test-project", "template": {"CPUs": 95, "typo": 1}}
    with patch(
        "gcp_quota_reporter.api.routers.simulation.get_quotas_for_projects", return_value=[quota]
    ):
        headers = {"Authorization": "Bearer valid_token"}
        ambiguous = client.post("/api/v1/simulate", json=body, headers=headers)
        targeted = client.post(
            "/api/v1/simulate", json={**body, "region": "us-east1"}, headers=headers
        )

    assert ambiguous.status_code == 422
    assert "specify the target region" in ambiguous.json()["detail"]
    assert targeted.json()["passed"] is False
    assert targeted.json()["unmatched_template_keys"] == ["typo"]
