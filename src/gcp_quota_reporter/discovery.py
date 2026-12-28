"""Project discovery from GCP organizations and folders."""

import logging
from collections.abc import Iterator

from google.cloud import resourcemanager_v3

logger = logging.getLogger(__name__)


class ProjectDiscovery:
    """Discover GCP projects within an organization or folder.

    Uses the Resource Manager API to enumerate projects.
    Authentication is handled via Application Default Credentials (gcloud auth).
    """

    def __init__(self) -> None:
        """Initialize the project discovery client."""
        self._projects_client = resourcemanager_v3.ProjectsClient()
        self._folders_client = resourcemanager_v3.FoldersClient()

    def list_projects_in_organization(self, org_id: str) -> Iterator[str]:
        """Yield active project IDs anywhere in an organization. org_id must be numeric."""
        if not org_id.isdigit():
            raise ValueError("org_id must be numeric")
        yield from self._list_projects_under(f"organizations/{org_id}")

    def list_projects_in_folder(self, folder_id: str) -> Iterator[str]:
        """Yield active project IDs in a folder and its subfolders recursively.

        Args:
            folder_id: Numeric GCP folder ID.
        """
        if not folder_id.isdigit():
            raise ValueError("folder_id must be numeric")
        yield from self._list_projects_under(f"folders/{folder_id}")

    def _list_projects_under(self, root: str) -> Iterator[str]:
        """Yield active project IDs under a resource, descending through all folders.

        Uses the List methods, which return direct children only and are strongly
        consistent. Errors on the root's own projects propagate. Errors below it are
        logged and skipped, so one inaccessible folder does not abort the scan.
        """
        logger.info(f"Discovering projects in: {root}")
        pending = [root]
        while pending:
            parent = pending.pop()
            try:
                request = resourcemanager_v3.ListProjectsRequest(parent=parent)
                for project in self._projects_client.list_projects(request=request):
                    yield project.project_id
            except Exception as e:
                if parent == root:
                    raise
                logger.warning(f"Error listing projects of {parent}: {e}")

            try:
                request = resourcemanager_v3.ListFoldersRequest(parent=parent)
                pending.extend(f.name for f in self._folders_client.list_folders(request=request))
            except Exception as e:
                logger.warning(f"Error listing subfolders of {parent}; results are partial: {e}")

    def list_projects(
        self,
        org_id: str | None = None,
        folder_id: str | None = None,
        project_ids: list[str] | None = None,
    ) -> list[str]:
        """List projects based on provided scope.

        Exactly one of org_id, folder_id, or project_ids must be provided.

        Args:
            org_id: Organization ID to search.
            folder_id: Folder ID to search.
            project_ids: Explicit list of project IDs.

        Returns:
            List of project IDs.

        Raises:
            ValueError: If none or multiple scopes are provided.
        """
        scopes_provided = sum(
            [
                org_id is not None,
                folder_id is not None,
                project_ids is not None,
            ]
        )

        if scopes_provided != 1:
            raise ValueError("Exactly one of org_id, folder_id, or project_ids must be provided")

        if project_ids is not None:
            return project_ids

        if org_id is not None:
            return list(self.list_projects_in_organization(org_id))

        return list(self.list_projects_in_folder(folder_id))  # type: ignore[arg-type]  # folder_id is non-None: scopes_provided == 1 with org_id and project_ids both None
