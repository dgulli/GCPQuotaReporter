from unittest.mock import MagicMock, patch

import pytest

from gcp_quota_reporter.api.routers.discovery import _background_gke_discovery


def test_trigger_gke_discovery(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123"}

    with patch(
        "gcp_quota_reporter.api.routers.discovery.BackgroundTasks.add_task"
    ) as mock_add_task:
        response = client.post(
            "/api/v1/discovery/gke",
            json={"project_id": "test-project"},
            headers={"Authorization": "Bearer valid_token"},
        )

        assert response.status_code == 202
        data = response.json()
        assert "job_id" in data
        assert data["status"] == "PENDING"

        mock_add_task.assert_called_once()


def test_list_projects(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123"}

    with patch("gcp_quota_reporter.api.routers.discovery.ProjectDiscovery") as mock_discovery_cls:
        mock_discovery_cls.return_value.list_projects.return_value = ["project-1", "project-2"]

        response = client.get(
            "/api/v1/discovery/projects?org_id=12345",
            headers={"Authorization": "Bearer valid_token"},
        )

        assert response.status_code == 200
        assert response.json()["projects"] == ["project-1", "project-2"]
        mock_discovery_cls.return_value.list_projects.assert_called_once_with(
            org_id="12345", folder_id=None, project_ids=None
        )


def test_list_projects_bad_request(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123"}
    response = client.get(
        "/api/v1/discovery/projects", headers={"Authorization": "Bearer valid_token"}
    )
    assert response.status_code == 400


def test_list_projects_by_project_ids(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123"}

    with patch("gcp_quota_reporter.api.routers.discovery.ProjectDiscovery") as mock_discovery_cls:
        mock_discovery_cls.return_value.list_projects.return_value = ["proj-a", "proj-b"]

        response = client.get(
            "/api/v1/discovery/projects?project_ids=proj-a&project_ids=proj-b",
            headers={"Authorization": "Bearer valid_token"},
        )

        assert response.status_code == 200
        assert response.json()["projects"] == ["proj-a", "proj-b"]
        mock_discovery_cls.return_value.list_projects.assert_called_once_with(
            org_id=None, folder_id=None, project_ids=["proj-a", "proj-b"]
        )


def test_background_gke_discovery_failed_state():
    """FAILED job state is set when the discovery workflow raises."""
    job_id = "test-job-failed"
    request = MagicMock()
    request.project_id = "proj"
    request.zone = "us-central1-c"
    request.cluster_name = "test-cluster"
    request.machine_type = "n4-standard-2"
    request.num_nodes = 3

    with (
        patch(
            "gcp_quota_reporter.api.routers.discovery.run_gke_discovery",
            side_effect=RuntimeError("cluster failed"),
        ),
        patch("gcp_quota_reporter.api.routers.discovery.set_job_state") as mock_set,
    ):
        _background_gke_discovery(job_id, request)

    calls = [call.args for call in mock_set.call_args_list]
    statuses = [c[1] for c in calls]
    assert "RUNNING" in statuses
    assert "FAILED" in statuses
    failed_call = next(c for c in mock_set.call_args_list if c.args[1] == "FAILED")
    assert "cluster failed" in failed_call.kwargs.get("error", "")


@pytest.mark.parametrize(
    "override",
    [
        {"project_id": "--impersonate-service-account=x"},
        {"cluster_name": "--flags-file=/etc/passwd"},
        {"cluster_name": "x" * 32},
        {"zone": "us-central1"},
        {"machine_type": "--async"},
        {"num_nodes": 0},
        {"num_nodes": 11},
    ],
)
def test_trigger_gke_discovery_rejects_unsafe_arguments(client, mock_id_token_verify, override):
    mock_id_token_verify.return_value = {"sub": "123"}
    with patch("gcp_quota_reporter.api.routers.discovery.run_gke_discovery") as mock_run:
        response = client.post(
            "/api/v1/discovery/gke",
            json={"project_id": "test-project", **override},
            headers={"Authorization": "Bearer valid_token"},
        )
    assert response.status_code == 422
    mock_run.assert_not_called()
