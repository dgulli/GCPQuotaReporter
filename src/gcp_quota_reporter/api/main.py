"""Public REST API entry point.

This module assembles the FastAPI application from its routers and registers
global exception handlers. The ``app`` object is the ASGI application used by
uvicorn (or any ASGI server) at deployment time.

Core domain logic (quota fetching, simulation, alerting) lives in the
sibling package modules and is shared between this API and the CLI entry point.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from google.api_core.exceptions import GoogleAPIError

from gcp_quota_reporter.api.routers import discovery, jobs, quotas, simulation

app = FastAPI(
    title="GCP Quota Reporter API",
    description=(
        "REST API for querying GCP quotas, simulating deployments, "
        "and running resource discovery jobs."
    ),
    version="1.0.0",
)

app.include_router(quotas.router)
app.include_router(simulation.router)
app.include_router(discovery.router)
app.include_router(jobs.router)


@app.exception_handler(GoogleAPIError)
def google_api_exception_handler(request: Request, exc: GoogleAPIError) -> JSONResponse:
    status_code = exc.code if exc.code else 500
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": "An error occurred while communicating with Google Cloud APIs.",
            "error_type": exc.__class__.__name__,
        },
    )


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}
