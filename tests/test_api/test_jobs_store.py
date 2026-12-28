from unittest import mock

from gcp_quota_reporter.api import jobs_store


def test_get_db_memory():
    with mock.patch("gcp_quota_reporter.api.jobs_store.firestore.Client") as mock_client:
        mock_client.side_effect = Exception("no credentials")
        jobs_store._db = None
        db = jobs_store.get_db()
        assert db == "memory"

        # Test cache
        db2 = jobs_store.get_db()
        assert db2 == "memory"


def test_get_db_firestore_fallback():
    with mock.patch("gcp_quota_reporter.api.jobs_store.firestore.Client") as mock_client:
        mock_client.side_effect = Exception("Firestore error")
        jobs_store._db = None
        db = jobs_store.get_db()
        assert db == "memory"


def test_get_db_firestore():
    with mock.patch("gcp_quota_reporter.api.jobs_store.firestore.Client") as mock_client:
        mock_client.return_value = "firestore_client"
        jobs_store._db = None
        db = jobs_store.get_db()
        assert db == "firestore_client"


def test_set_and_get_job_state_memory():
    jobs_store._db = "memory"
    jobs_store.set_job_state("job1", "RUNNING", result={"a": 1})

    state = jobs_store.get_job_state("job1")
    assert state is not None
    assert state.status == "RUNNING"
    assert state.result == {"a": 1}
    assert state.error is None


def test_set_and_get_job_state_firestore():
    mock_db = mock.MagicMock()
    jobs_store._db = mock_db

    jobs_store.set_job_state("job2", "FAILED", error="test error")
    mock_db.collection.assert_called_with("gcp_quota_reporter_jobs")
    mock_db.collection().document.assert_called_with("job2")
    mock_db.collection().document().set.assert_called_with(
        {"status": "FAILED", "result": None, "error": "test error"}, merge=True
    )

    mock_doc = mock.MagicMock()
    mock_doc.exists = True
    mock_doc.to_dict.return_value = {"status": "FAILED", "result": None, "error": None}
    mock_db.collection().document().get.return_value = mock_doc

    state = jobs_store.get_job_state("job2")
    assert state is not None
    assert state.status == "FAILED"


def test_get_job_state_firestore_not_found():
    mock_db = mock.MagicMock()
    jobs_store._db = mock_db

    mock_doc = mock.MagicMock()
    mock_doc.exists = False
    mock_db.collection().document().get.return_value = mock_doc

    state = jobs_store.get_job_state("job3")
    assert state is None
