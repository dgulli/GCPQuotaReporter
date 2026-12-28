"""Alerting module with Pub/Sub integration."""

__all__ = ["QuotaAlerter", "format_alerts_summary"]

import json
import logging

from google.cloud import pubsub_v1

from gcp_quota_reporter.models import AlertEvent, QuotaInfo, SimulatedQuotaInfo, ThresholdConfig

logger = logging.getLogger(__name__)


class QuotaAlerter:
    """Check quota thresholds and publish alerts to Pub/Sub.

    Evaluates quotas against configurable thresholds and publishes
    alerts to a Pub/Sub topic for downstream processing.
    """

    def __init__(
        self,
        pubsub_topic: str | None = None,
        config: ThresholdConfig | None = None,
    ) -> None:
        """Initialize the alerter.

        Args:
            pubsub_topic: Full Pub/Sub topic path (e.g., 'projects/my-project/topics/alerts').
            config: Threshold configuration. Uses defaults if not provided.
        """
        self.pubsub_topic = pubsub_topic
        self.config = config or ThresholdConfig()
        self._publisher: pubsub_v1.PublisherClient | None = None

    @property
    def publisher(self) -> pubsub_v1.PublisherClient:
        """Lazy-load the Pub/Sub publisher client."""
        if self._publisher is None:
            self._publisher = pubsub_v1.PublisherClient()
        return self._publisher

    def check_quotas(self, quotas: list[QuotaInfo | SimulatedQuotaInfo]) -> list[AlertEvent]:
        """Check quotas against thresholds and generate alerts.

        Args:
            quotas: List of quotas to check.

        Returns:
            List of AlertEvent instances for quotas exceeding thresholds.
        """
        alerts = []

        for quota in quotas:
            check_percent = (
                quota.projected_usage_percent
                if isinstance(quota, SimulatedQuotaInfo)
                else quota.usage_percent
            )
            severity = self.config.get_severity(check_percent)
            if severity:
                threshold = self.config.critical if severity == "critical" else self.config.warning
                if isinstance(quota, SimulatedQuotaInfo):
                    alert = AlertEvent.from_simulated_quota(quota, severity, threshold)
                else:
                    alert = AlertEvent.from_quota(quota, severity, threshold)
                alerts.append(alert)
                logger.info(
                    f"Alert generated: {severity.upper()} - {quota.name} at {check_percent:.1f}%"
                )

        return alerts

    def publish_alerts(self, alerts: list[AlertEvent]) -> int:
        """Publish alerts to Pub/Sub topic.

        Args:
            alerts: List of alerts to publish.

        Returns:
            Number of successfully published alerts.

        Raises:
            ValueError: If no Pub/Sub topic is configured.
        """
        if not self.pubsub_topic:
            raise ValueError("No Pub/Sub topic configured")

        if not alerts:
            logger.info("No alerts to publish")
            return 0

        published = 0
        futures = []

        for alert in alerts:
            data = json.dumps(alert.model_dump(mode="json"), default=str).encode("utf-8")
            future = self.publisher.publish(
                self.pubsub_topic,
                data,
                severity=alert.severity,
                project_id=alert.project_id,
                quota_id=alert.quota_id,
            )
            futures.append((alert, future))

        for alert, future in futures:
            try:
                message_id = future.result(timeout=30)
                logger.debug(f"Published alert {alert.quota_id}: {message_id}")
                published += 1
            except Exception as e:
                logger.error(f"Failed to publish alert for {alert.quota_id}: {e}")

        logger.info(f"Published {published}/{len(alerts)} alerts to {self.pubsub_topic}")
        return published

    def check_and_alert(
        self, quotas: list[QuotaInfo | SimulatedQuotaInfo]
    ) -> tuple[list[AlertEvent], int]:
        """Check quotas and publish any resulting alerts.

        Convenience method that combines check_quotas and publish_alerts.

        Note: If no pubsub_topic is configured, alerts are generated and returned
        but not published; a warning is logged instead of raising ValueError.
        To require publishing, call publish_alerts() directly — it raises ValueError
        when no topic is configured.

        Args:
            quotas: List of quotas to check.

        Returns:
            Tuple of (alerts generated, number published).
        """
        alerts = self.check_quotas(quotas)

        if alerts and self.pubsub_topic:
            published = self.publish_alerts(alerts)
        else:
            published = 0
            if alerts:
                logger.warning(f"Generated {len(alerts)} alerts but no Pub/Sub topic configured")

        return alerts, published


def _format_alert_line(alert: AlertEvent) -> str:
    return (
        f"  - {alert.quota_name} ({alert.project_id}, {alert.location}): {alert.usage_percent:.1f}%"
    )


def format_alerts_summary(alerts: list[AlertEvent]) -> str:
    """Format alerts as a summary string.

    Args:
        alerts: List of alerts.

    Returns:
        Human-readable summary string.
    """
    if not alerts:
        return "No alerts generated."

    critical = [a for a in alerts if a.severity == "critical"]
    warning = [a for a in alerts if a.severity == "warning"]

    lines = [
        f"Alert Summary: {len(critical)} critical, {len(warning)} warning",
        "",
    ]

    if critical:
        lines.append("**CRITICAL:**")
        for alert in critical:
            lines.append(_format_alert_line(alert))

    if warning:
        lines.append("**WARNING:**")
        for alert in warning:
            lines.append(_format_alert_line(alert))

    return "\n".join(lines)
