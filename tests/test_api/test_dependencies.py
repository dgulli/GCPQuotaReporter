import pytest
from fastapi import Depends

from gcp_quota_reporter.api.dependencies import verify_token
from gcp_quota_reporter.api.main import app


def test_verify_token_valid(mock_id_token_verify, client):
    mock_id_token_verify.return_value = {"sub": "1234567890", "email": "test@example.com"}

    # Create a test endpoint protected by verify_token
    @app.get("/test-auth", dependencies=[Depends(verify_token)])
    def test_auth():
        return {"status": "authorized"}

    response = client.get("/test-auth", headers={"Authorization": "Bearer valid_token"})

    assert response.status_code == 200
    assert response.json() == {"status": "authorized"}
    mock_id_token_verify.assert_called_once()


def test_verify_token_invalid(mock_id_token_verify, client):
    mock_id_token_verify.side_effect = ValueError("Invalid token")

    response = client.get("/test-auth", headers={"Authorization": "Bearer invalid_token"})

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid authentication credentials"


def test_verify_token_missing(client):
    response = client.get("/test-auth")

    assert response.status_code in [401, 403]
    # Depending on FastAPI version, it might return 401 or 403 when HTTPBearer is missing
    # Just asserting it's an auth error.


def test_verify_token_passes_expected_audience(mock_id_token_verify, client, monkeypatch):
    monkeypatch.setenv("EXPECTED_AUDIENCE", "https://quota-reporter.run.app")
    mock_id_token_verify.return_value = {"sub": "123", "email": "svc@example.com"}

    response = client.get("/test-auth", headers={"Authorization": "Bearer valid_token"})

    assert response.status_code == 200
    assert mock_id_token_verify.call_args.kwargs["audience"] == "https://quota-reporter.run.app"


@pytest.mark.parametrize("missing", ["EXPECTED_AUDIENCE", "TRUST_CLOUD_RUN_IAM", "K_SERVICE"])
def test_verify_token_fails_closed_when_misconfigured(
    mock_id_token_verify, client, monkeypatch, missing
):
    """The IAM opt-out counts only on Cloud Run, so losing any one setting must reject."""
    monkeypatch.delenv(missing)

    response = client.get("/api/v1/jobs/x", headers={"Authorization": "Bearer valid_token"})

    assert response.status_code == 500
    mock_id_token_verify.assert_not_called()


@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ({"email": "allowed@example.com", "email_verified": True}, 404),
        ({"email": "intruder@example.com", "email_verified": True}, 403),
        ({"email": "allowed@example.com", "email_verified": False}, 403),
        ({"email": "allowed@example.com"}, 403),
        ({}, 403),
    ],
)
def test_verify_token_enforces_allowed_callers(
    mock_id_token_verify, client, monkeypatch, claims, expected
):
    monkeypatch.delenv("K_SERVICE")
    monkeypatch.setenv("ALLOWED_CALLERS", "Allowed@Example.com, svc@proj.iam.gserviceaccount.com")
    mock_id_token_verify.return_value = {"sub": "123", **claims}

    response = client.get("/api/v1/jobs/x", headers={"Authorization": "Bearer valid_token"})

    assert response.status_code == expected
