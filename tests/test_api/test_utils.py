"""Tests for GCP_RETRY policy behavior."""

import pytest
from google.api_core.exceptions import NotFound, ResourceExhausted
from tenacity import RetryError

from gcp_quota_reporter.client import GCP_RETRY


def test_gcp_retry_retries_on_resource_exhausted():
    """GCP_RETRY retries when ResourceExhausted is raised."""
    call_count = 0

    @GCP_RETRY
    def flaky():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ResourceExhausted("quota exceeded")
        return "ok"

    assert flaky() == "ok"
    assert call_count == 3


def test_gcp_retry_does_not_retry_non_retryable():
    """GCP_RETRY does not retry non-retryable exceptions like NotFound."""
    call_count = 0

    @GCP_RETRY
    def always_fails():
        nonlocal call_count
        call_count += 1
        raise NotFound("resource missing")

    with pytest.raises(NotFound):
        always_fails()
    assert call_count == 1


def test_gcp_retry_stops_after_max_attempts():
    """GCP_RETRY gives up after 5 attempts."""
    call_count = 0

    @GCP_RETRY
    def always_exhausted():
        nonlocal call_count
        call_count += 1
        raise ResourceExhausted("always failing")

    with pytest.raises(RetryError):
        always_exhausted()
    assert call_count == 5
