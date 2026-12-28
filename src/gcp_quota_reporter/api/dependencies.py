"""FastAPI dependency injection: OIDC token verification and caller authorization."""

import logging
import os
from typing import Annotated, TypedDict

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.auth.transport import requests
from google.oauth2 import id_token

logger = logging.getLogger(__name__)

security = HTTPBearer()


class OidcIdInfo(TypedDict, total=False):
    """Decoded OIDC identity token claims from Google Auth."""

    sub: str
    email: str
    aud: str
    iat: int
    exp: int
    iss: str
    email_verified: bool


def _get_allowed_callers() -> set[str]:
    """Parse the comma-separated ALLOWED_CALLERS env var into lowercase emails."""
    raw = os.environ.get("ALLOWED_CALLERS", "")
    return {entry.strip().lower() for entry in raw.split(",") if entry.strip()}


def _trusts_cloud_run_iam() -> bool:
    """Return whether the operator has delegated authorization to the Cloud Run IAM check."""
    opted_in = os.environ.get("TRUST_CLOUD_RUN_IAM", "").strip().lower() == "true"
    return opted_in and bool(os.environ.get("K_SERVICE"))


def _configuration_error(message: str) -> HTTPException:
    logger.error(message)
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Server authentication configuration error",
    )


def verify_token(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(security)],
) -> OidcIdInfo:
    """Verify a Google-signed OIDC Bearer token and authorize its caller.

    Any Google service account can obtain a token for any audience, so a valid token
    alone does not authorize a caller. Incomplete configuration fails closed with HTTP 500.

    Environment variables:
        EXPECTED_AUDIENCE: Required ``aud`` claim (e.g., your Cloud Run service URL).
        ALLOWED_CALLERS: Comma-separated emails of authorized users or service accounts.
            Callers not on the list receive HTTP 403.
        TRUST_CLOUD_RUN_IAM: Set to "true" to run without ALLOWED_CALLERS on Cloud Run.
            Only safe when the service requires IAM authentication.
    """
    audience = os.environ.get("EXPECTED_AUDIENCE")
    if not audience:
        raise _configuration_error("EXPECTED_AUDIENCE must be configured")

    allowed_callers = _get_allowed_callers()
    if not allowed_callers and not _trusts_cloud_run_iam():
        raise _configuration_error(
            "ALLOWED_CALLERS must be configured, or TRUST_CLOUD_RUN_IAM=true on Cloud Run"
        )

    try:
        id_info: OidcIdInfo = id_token.verify_oauth2_token(
            credentials.credentials, requests.Request(), audience=audience
        )
    except ValueError as e:
        logger.warning("Token validation failed: %s", type(e).__name__)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        ) from e

    if allowed_callers:
        caller_email = (id_info.get("email") or "").lower()
        if id_info.get("email_verified") is not True or caller_email not in allowed_callers:
            logger.warning("Unauthorized caller attempted API access")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Caller is not authorized",
            )

    return id_info
