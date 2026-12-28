"""Integration tests for API app initialization and route registration."""

from fastapi.testclient import TestClient

from gcp_quota_reporter.api.main import app

client = TestClient(app, raise_server_exceptions=True)


def test_main_app_exists():
    assert app is not None


def test_health_check_returns_200():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_schema_is_populated():
    schema = app.openapi()
    assert "paths" in schema
    assert len(schema["paths"]) > 0


def test_google_api_error_handler_returns_json(client):
    """GoogleAPIError exception handler returns JSON with status code and error_type."""
    from unittest.mock import MagicMock, patch

    from google.api_core.exceptions import GoogleAPIError

    mock_exc = MagicMock(spec=GoogleAPIError)
    mock_exc.code = 429
    mock_exc.__class__.__name__ = "ResourceExhausted"

    with patch(
        "gcp_quota_reporter.api.routers.quotas.get_quotas_for_projects", side_effect=mock_exc
    ):
        from unittest.mock import patch as _patch

        with _patch("gcp_quota_reporter.api.main.app.dependency_overrides", {}):
            pass  # just ensure handler is registered

    # Test handler directly via the app exception handler mechanism

    from fastapi import Request

    from gcp_quota_reporter.api.main import google_api_exception_handler

    mock_request = MagicMock(spec=Request)
    response = google_api_exception_handler(mock_request, mock_exc)
    assert response.status_code == 429
    import json

    body = json.loads(response.body)
    assert body["error_type"] == "ResourceExhausted"


class TestRouteRegistration:
    """Verify all four router domains are mounted — unauthenticated requests return 401, not 404."""

    def test_quotas_route_registered(self):
        response = client.get("/api/v1/quotas/some-project")
        assert response.status_code == 401

    def test_simulation_route_registered(self):
        response = client.post("/api/v1/simulate", json={})
        assert response.status_code == 401

    def test_discovery_projects_route_registered(self):
        response = client.get("/api/v1/discovery/projects")
        assert response.status_code == 401

    def test_discovery_gke_route_registered(self):
        response = client.post("/api/v1/discovery/gke", json={})
        assert response.status_code == 401

    def test_jobs_route_registered(self):
        response = client.get("/api/v1/jobs/some-id")
        assert response.status_code == 401
