from gcp_quota_reporter.api.jobs_store import set_job_state


def test_get_job_status(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123"}

    # Store dummy data directly in memory store for testing
    job_id = "test-job-123"
    set_job_state(job_id, "COMPLETED", result={"metric": 10.0})

    response = client.get(f"/api/v1/jobs/{job_id}", headers={"Authorization": "Bearer valid_token"})

    assert response.status_code == 200
    data = response.json()
    assert data["job_id"] == job_id
    assert data["status"] == "COMPLETED"
    assert data["result"] == {"metric": 10.0}


def test_get_job_status_not_found(client, mock_id_token_verify):
    mock_id_token_verify.return_value = {"sub": "123"}

    response = client.get(
        "/api/v1/jobs/non-existent-job", headers={"Authorization": "Bearer valid_token"}
    )

    assert response.status_code == 404
