"""Report generation for quota data."""

__all__ = ["QuotaReporter"]

import csv
import io
import json
import logging
from datetime import UTC, datetime
from typing import Literal

from gcp_quota_reporter.models import QuotaInfo, SimulatedQuotaInfo, ThresholdConfig

logger = logging.getLogger(__name__)


class QuotaReporter:
    """Generate reports from quota data in various formats.

    Supports Markdown (primary), JSON, and CSV output formats.
    """

    def __init__(
        self,
        quotas: list[QuotaInfo | SimulatedQuotaInfo],
        thresholds: ThresholdConfig | None = None,
    ) -> None:
        """Initialize the reporter with quota data.

        Args:
            quotas: List of QuotaInfo or SimulatedQuotaInfo instances to report on.
            thresholds: Threshold config for severity indicators in Markdown output.
                        Defaults to warning=70%, critical=90%.
        """
        self.quotas = quotas
        self._thresholds = thresholds or ThresholdConfig()

    @staticmethod
    def _check_percent(q: QuotaInfo | SimulatedQuotaInfo) -> float:
        """Return the relevant usage percentage for sorting/filtering."""
        return q.projected_usage_percent if isinstance(q, SimulatedQuotaInfo) else q.usage_percent

    def generate(
        self,
        output_format: Literal["markdown", "json", "csv"] = "markdown",
        threshold: float = 0.0,
        sort_by_usage: bool = True,
    ) -> str:
        """Generate a report in the specified format.

        Args:
            output_format: Output format ('markdown', 'json', 'csv').
            threshold: Only include quotas with usage >= this percentage.
            sort_by_usage: If True, sort by usage percentage descending.

        Returns:
            Formatted report string.
        """
        filtered = [q for q in self.quotas if self._check_percent(q) >= threshold]
        logger.debug(
            f"Generating {output_format} report: "
            f"{len(filtered)} quotas above {threshold}% threshold"
        )

        if sort_by_usage:
            filtered.sort(key=self._check_percent, reverse=True)

        if output_format == "json":
            return self._generate_json(filtered)
        elif output_format == "csv":
            return self._generate_csv(filtered)
        else:
            return self._generate_markdown(filtered, threshold)

    def _generate_markdown(
        self, quotas: list[QuotaInfo | SimulatedQuotaInfo], threshold: float
    ) -> str:
        """Generate Markdown report.

        Args:
            quotas: Filtered quota list.
            threshold: Threshold used for filtering.

        Returns:
            Markdown formatted string.
        """
        lines = [
            "# GCP Quota Report",
            "",
            f"**Generated:** {datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%S UTC')}",
            f"**Total Quotas:** {len(quotas)}",
            f"**Threshold:** {threshold}%",
            "",
        ]

        # Summary statistics
        critical = [q for q in quotas if self._check_percent(q) >= self._thresholds.critical]
        warning = [
            q
            for q in quotas
            if self._thresholds.warning <= self._check_percent(q) < self._thresholds.critical
        ]

        if critical:
            lines.append(
                f"> ⚠️ **{len(critical)} quotas at CRITICAL level "
                f"(≥{self._thresholds.critical:.0f}%)**"
            )
        if warning:
            lines.append(
                f"> ⚡ **{len(warning)} quotas at WARNING level "
                f"(≥{self._thresholds.warning:.0f}%)**"
            )
        lines.append("")

        # Group by project
        by_project: dict[str, list[QuotaInfo | SimulatedQuotaInfo]] = {}
        for q in quotas:
            by_project.setdefault(q.project_id, []).append(q)

        for project_id, project_quotas in by_project.items():
            lines.append(f"## Project: `{project_id}`")
            lines.append("")
            # Check if we have simulated quotas in this project to adapt the table headers
            has_simulated = any(isinstance(q, SimulatedQuotaInfo) for q in project_quotas)

            if has_simulated:
                lines.append(
                    "| Service | Quota | Location | Type | Limit | Current Usage "
                    "| Projected Usage | Projected % |"
                )
                lines.append(
                    "|---------|-------|----------|------|------:|--------------:"
                    "|----------------:|------------:|"
                )
            else:
                lines.append("| Service | Quota | Location | Type | Usage | Limit | % Used |")
                lines.append("|---------|-------|----------|------|------:|------:|-------:|")

            for q in project_quotas:
                if isinstance(q, SimulatedQuotaInfo):
                    severity = self._get_severity_indicator(self._check_percent(q))
                    lines.append(
                        f"| {q.service} | {q.name} | {q.location} | {q.limit_type} | "
                        f"{q.limit:.0f} | {q.usage:.0f} | {q.projected_usage:.0f} | "
                        f"{severity}{q.projected_usage_percent:.1f}% |"
                    )
                else:
                    severity = self._get_severity_indicator(q.usage_percent)
                    lines.append(
                        f"| {q.service} | {q.name} | {q.location} | {q.limit_type} | "
                        f"{q.usage:.0f} | {q.limit:.0f} | {severity}{q.usage_percent:.1f}% |"
                    )

            lines.append("")

        return "\n".join(lines)

    def _get_severity_indicator(self, usage_percent: float) -> str:
        """Get emoji indicator for severity level based on configured thresholds."""
        if usage_percent >= self._thresholds.critical:
            return "🔴 "
        elif usage_percent >= self._thresholds.warning:
            return "🟡 "
        elif usage_percent >= 50:
            return "🟢 "
        return ""

    def _generate_json(self, quotas: list[QuotaInfo | SimulatedQuotaInfo]) -> str:
        """Generate JSON report.

        Args:
            quotas: Filtered quota list.

        Returns:
            JSON formatted string.
        """
        data = {
            "generated_at": datetime.now(UTC).isoformat(),
            "total_quotas": len(quotas),
            "quotas": [q.model_dump(mode="json") for q in quotas],
        }
        return json.dumps(data, indent=2)

    def _generate_csv(self, quotas: list[QuotaInfo | SimulatedQuotaInfo]) -> str:
        """Generate CSV report.

        Args:
            quotas: Filtered quota list.

        Returns:
            CSV formatted string.
        """
        output = io.StringIO()
        writer = csv.writer(output)

        has_simulated = any(isinstance(q, SimulatedQuotaInfo) for q in quotas)

        # Header
        headers = [
            "project_id",
            "service",
            "quota_id",
            "name",
            "quota_type",
            "limit_type",
            "scope",
            "region",
            "limit",
            "unit",
        ]

        if has_simulated:
            headers.extend(
                [
                    "current_usage",
                    "current_usage_percent",
                    "projected_usage",
                    "projected_usage_percent",
                ]
            )
        else:
            headers.extend(["usage", "usage_percent"])

        writer.writerow(headers)

        # Data rows
        for q in quotas:
            row = [
                q.project_id,
                q.service,
                q.quota_id,
                q.name,
                q.quota_type,
                q.limit_type,
                q.scope,
                q.region or "",
                q.limit,
                q.unit,
            ]

            if has_simulated:
                if isinstance(q, SimulatedQuotaInfo):
                    row.extend(
                        [
                            q.usage,
                            q.usage_percent,
                            q.projected_usage,
                            q.projected_usage_percent,
                        ]
                    )
                else:
                    row.extend([q.usage, q.usage_percent, q.usage, q.usage_percent])
            else:
                row.extend([q.usage, q.usage_percent])

            writer.writerow(row)

        return output.getvalue()

    def get_quotas_by_severity(self) -> dict[str, list[QuotaInfo | SimulatedQuotaInfo]]:
        """Return quotas grouped by severity ('critical', 'warning', 'ok')."""
        w = self._thresholds.warning
        c = self._thresholds.critical
        return {
            "critical": [q for q in self.quotas if self._check_percent(q) >= c],
            "warning": [q for q in self.quotas if w <= self._check_percent(q) < c],
            "ok": [q for q in self.quotas if self._check_percent(q) < w],
        }
