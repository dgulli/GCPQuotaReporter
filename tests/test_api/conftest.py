from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from gcp_quota_reporter.api import jobs_store
from gcp_quota_reporter.api.main import app


@pytest.fixture(autouse=True)
def mock_firestore_db():
    jobs_store._db = "memory"
    yield
    jobs_store._db = None
    jobs_store._in_memory_store = None


@pytest.fixture(autouse=True)
def auth_config(monkeypatch):
    """Run as a Cloud Run service that relies on its IAM check, unless a test overrides it."""
    monkeypatch.setenv("EXPECTED_AUDIENCE", "https://quota-reporter.run.app")
    monkeypatch.setenv("K_SERVICE", "gcp-quota-reporter")
    monkeypatch.setenv("TRUST_CLOUD_RUN_IAM", "true")
    monkeypatch.delenv("ALLOWED_CALLERS", raising=False)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def mock_id_token_verify():
    with patch("gcp_quota_reporter.api.dependencies.id_token.verify_oauth2_token") as mock_verify:
        yield mock_verify
