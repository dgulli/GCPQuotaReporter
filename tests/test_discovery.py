"""Tests for discovery.py."""

from unittest.mock import MagicMock, patch

import pytest
from google.cloud import resourcemanager_v3

from gcp_quota_reporter.discovery import ProjectDiscovery


class TestListProjectsValidation:
    def test_requires_exactly_one_scope(self) -> None:
        with (
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"),
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"),
        ):
            discovery = ProjectDiscovery()
            with pytest.raises(ValueError, match="Exactly one"):
                discovery.list_projects()

    def test_rejects_multiple_scopes(self) -> None:
        with (
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"),
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"),
        ):
            discovery = ProjectDiscovery()
            with pytest.raises(ValueError, match="Exactly one"):
                discovery.list_projects(org_id="123", folder_id="456")

    def test_returns_explicit_project_ids_unchanged(self) -> None:
        with (
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"),
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"),
        ):
            discovery = ProjectDiscovery()
            result = discovery.list_projects(project_ids=["proj-a", "proj-b"])
        assert result == ["proj-a", "proj-b"]

    def test_org_id_must_be_numeric(self) -> None:
        with (
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"),
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"),
        ):
            discovery = ProjectDiscovery()
            with pytest.raises(ValueError, match="numeric"):
                list(discovery.list_projects_in_organization("not-a-number"))

    def test_folder_id_must_be_numeric(self) -> None:
        with (
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"),
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"),
        ):
            discovery = ProjectDiscovery()
            with pytest.raises(ValueError, match="numeric"):
                list(discovery.list_projects_in_folder("not-a-number"))

    def test_list_projects_in_organization_returns_project_ids(self) -> None:
        """list_projects_in_organization yields project IDs from API."""
        mock_project = MagicMock()
        mock_project.project_id = "my-project"
        with (
            patch(
                "gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"
            ) as mock_proj_cls,
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"),
        ):
            mock_proj_cls.return_value.list_projects.return_value = [mock_project]
            discovery = ProjectDiscovery()
            result = list(discovery.list_projects_in_organization("123456"))
        assert result == ["my-project"]

    def test_list_projects_in_folder_returns_direct_project_ids(self) -> None:
        """list_projects_in_folder yields direct project IDs and recurses into subfolders."""
        mock_project = MagicMock()
        mock_project.project_id = "folder-project"
        with (
            patch(
                "gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"
            ) as mock_proj_cls,
            patch(
                "gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"
            ) as mock_folders_cls,
        ):
            mock_proj_cls.return_value.list_projects.return_value = [mock_project]
            mock_folders_cls.return_value.list_folders.return_value = []
            discovery = ProjectDiscovery()
            result = list(discovery.list_projects_in_folder("999"))
        assert result == ["folder-project"]

    def test_list_projects_via_org_id(self) -> None:
        """list_projects delegates to list_projects_in_organization when org_id provided."""
        mock_project = MagicMock()
        mock_project.project_id = "org-project"
        with (
            patch(
                "gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"
            ) as mock_proj_cls,
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"),
        ):
            mock_proj_cls.return_value.list_projects.return_value = [mock_project]
            discovery = ProjectDiscovery()
            result = discovery.list_projects(org_id="123456")
        assert result == ["org-project"]

    def test_list_projects_via_folder_id(self) -> None:
        """list_projects delegates to list_projects_in_folder when folder_id provided."""
        mock_project = MagicMock()
        mock_project.project_id = "folder-project"
        with (
            patch(
                "gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"
            ) as mock_proj_cls,
            patch(
                "gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"
            ) as mock_folders_cls,
        ):
            mock_proj_cls.return_value.list_projects.return_value = [mock_project]
            mock_folders_cls.return_value.list_folders.return_value = []
            discovery = ProjectDiscovery()
            result = discovery.list_projects(folder_id="456789")
        assert result == ["folder-project"]


class TestHierarchyTraversal:
    """An organization with projects at the root and two folders deep."""

    PROJECTS = {
        "organizations/1": ["root-project"],
        "folders/10": ["child-project"],
        "folders/11": ["sibling-project"],
        "folders/100": ["grandchild-project"],
    }
    FOLDERS = {"organizations/1": ["folders/10", "folders/11"], "folders/10": ["folders/100"]}

    def _discovery(self, denied: str | None = None) -> ProjectDiscovery:
        def list_projects(request):
            if request.parent == denied:
                raise PermissionError(denied)
            return [
                resourcemanager_v3.Project(project_id=p)
                for p in self.PROJECTS.get(request.parent, [])
            ]

        def list_folders(request):
            if request.parent == denied:
                raise PermissionError(denied)
            return [resourcemanager_v3.Folder(name=f) for f in self.FOLDERS.get(request.parent, [])]

        with (
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.ProjectsClient"),
            patch("gcp_quota_reporter.discovery.resourcemanager_v3.FoldersClient"),
        ):
            discovery = ProjectDiscovery()
        discovery._projects_client.list_projects.side_effect = list_projects
        discovery._folders_client.list_folders.side_effect = list_folders
        return discovery

    def test_organization_scan_includes_nested_folders(self) -> None:
        assert set(self._discovery().list_projects(org_id="1")) == {
            "root-project",
            "child-project",
            "sibling-project",
            "grandchild-project",
        }

    def test_folder_scan_stays_inside_the_folder(self) -> None:
        assert set(self._discovery().list_projects(folder_id="10")) == {
            "child-project",
            "grandchild-project",
        }

    def test_inaccessible_folder_does_not_hide_its_siblings(self) -> None:
        projects = self._discovery(denied="folders/10").list_projects(org_id="1")
        assert set(projects) == {"root-project", "sibling-project"}

    def test_inaccessible_root_raises(self) -> None:
        with pytest.raises(PermissionError):
            self._discovery(denied="organizations/1").list_projects(org_id="1")
