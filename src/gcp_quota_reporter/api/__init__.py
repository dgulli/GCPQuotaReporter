"""GCP Quota Reporter REST API package.

Import ``app`` from here to get the assembled ASGI application:

    from gcp_quota_reporter.api import app
"""

from gcp_quota_reporter.api.main import app

__all__ = ["app"]
