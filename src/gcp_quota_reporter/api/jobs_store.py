"""In-memory and Firestore-backed job state store.

Module-level singletons `_db` and `_in_memory_store` are initialized once on
first call to get_db(). This matches Cloud Run's single-process deployment model
where the GIL makes simple reference assignments thread-safe. If multi-threaded
access is needed in future, wrap mutations with threading.Lock.
"""

import logging
from typing import Literal

from google.cloud import firestore
from pydantic import BaseModel

from gcp_quota_reporter.api.models.jobs import JobStatus

logger = logging.getLogger(__name__)

_db: firestore.Client | None | Literal["memory"] = None
_in_memory_store: dict[str, "JobState"] | None = (
    None  # Lazy: initialized on first get_db("memory") call
)


def _get_in_memory_store() -> dict[str, "JobState"]:
    global _in_memory_store
    if _in_memory_store is None:
        _in_memory_store = {}
    return _in_memory_store


class JobState(BaseModel):
    status: JobStatus
    result: dict[str, float] | None = None
    error: str | None = None


def get_db() -> firestore.Client | Literal["memory"]:
    global _db
    if _db is None:
        try:
            _db = firestore.Client()
        except Exception as e:
            logger.debug(f"Firestore initialization failed: {e}. Falling back to in-memory store.")
            _db = "memory"
    return _db


def set_job_state(
    job_id: str, status: JobStatus, result: dict[str, float] | None = None, error: str | None = None
) -> None:
    db = get_db()
    state = JobState(status=status, result=result, error=error)
    if db == "memory":
        _get_in_memory_store()[job_id] = state
        return

    doc_ref = db.collection("gcp_quota_reporter_jobs").document(job_id)  # type: ignore[union-attr]  # db is FirestoreClient here
    doc_ref.set(state.model_dump(), merge=True)


def get_job_state(job_id: str) -> JobState | None:
    db = get_db()
    if db == "memory":
        return _get_in_memory_store().get(job_id)

    doc_ref = db.collection("gcp_quota_reporter_jobs").document(job_id)  # type: ignore[union-attr]  # db is FirestoreClient here
    doc = doc_ref.get()
    if doc.exists:
        return JobState(**doc.to_dict())
    return None
