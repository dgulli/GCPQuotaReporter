"""Command-line interface for GCP Quota Reporter."""

import logging
import os
import sys
import tempfile
from pathlib import Path

import click
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from gcp_quota_reporter.alerter import AlertEvent, QuotaAlerter, format_alerts_summary
from gcp_quota_reporter.client import get_quotas_for_projects
from gcp_quota_reporter.discovery import ProjectDiscovery
from gcp_quota_reporter.models import ThresholdConfig
from gcp_quota_reporter.reporter import QuotaReporter
from gcp_quota_reporter.simulator import find_unmatched_keys, load_template, simulate_quotas

console = Console()
err_console = Console(stderr=True)


def _write_file_atomic(path: Path, content: str) -> None:
    temp_fd, temp_path = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(temp_fd, "w") as f:
            f.write(content)
        os.replace(temp_path, path)
    except Exception:
        os.unlink(temp_path)
        raise


def _exit_for_alerts(alerts: list[AlertEvent]) -> None:
    """Exit with a code based on the highest alert severity found.

    Exit codes:
      0 = All quotas OK
      1 = Warnings found
      2 = Critical issues found
    """
    critical_count = sum(1 for a in alerts if a.severity == "critical")
    warning_count = sum(1 for a in alerts if a.severity == "warning")
    if critical_count > 0:
        sys.exit(2)
    elif warning_count > 0:
        sys.exit(1)
    else:
        sys.exit(0)


def setup_logging(verbose: bool) -> None:
    """Configure logging with Rich handler.

    Args:
        verbose: If True, set DEBUG level.
    """
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(message)s",
        handlers=[RichHandler(console=err_console, rich_tracebacks=True)],
    )


@click.group()
@click.version_option()
@click.option("-v", "--verbose", is_flag=True, help="Enable verbose output")
def cli(verbose: bool) -> None:
    """GCP Quota Reporter - Monitor and report on GCP quota usage."""
    setup_logging(verbose)


@cli.command()
@click.option("--org", "org_id", help="Organization ID to scan")
@click.option("--folder", "folder_id", help="Folder ID to scan")
@click.option("--project", "project_ids", multiple=True, help="Specific project ID(s)")
@click.option("--service", help="Filter by service (e.g., compute.googleapis.com)")
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["markdown", "json", "csv"]),
    default="markdown",
    help="Output format",
)
@click.option("--threshold", type=float, default=0.0, help="Minimum usage % to include")
@click.option("-o", "--output", type=click.Path(), help="Output file path")
def report(
    org_id: str | None,
    folder_id: str | None,
    project_ids: tuple[str, ...],
    service: str | None,
    output_format: str,
    threshold: float,
    output: str | None,
) -> None:
    """Generate a quota usage report.

    Specify --org, --folder, or --project to define scope.
    """
    if not (org_id or folder_id or project_ids):
        raise click.UsageError("Must specify --org, --folder, or --project")

    with err_console.status("Discovering projects..."):
        discovery = ProjectDiscovery()
        projects = discovery.list_projects(
            org_id=org_id,
            folder_id=folder_id,
            project_ids=list(project_ids) if project_ids else None,
        )

    err_console.print(f"Found [cyan]{len(projects)}[/cyan] projects")

    with err_console.status(f"Fetching quotas for {len(projects)} projects..."):
        quotas = get_quotas_for_projects(projects, service_filter=service)

    err_console.print(f"Retrieved [cyan]{len(quotas)}[/cyan] quotas")

    reporter = QuotaReporter(quotas)
    report_content = reporter.generate(
        output_format=output_format,  # type: ignore[arg-type]  # Click validates against choices; value is always a valid Literal["markdown","json","csv"]
        threshold=threshold,
    )

    if output:
        out_path = Path(output).resolve()
        cwd = Path.cwd().resolve()
        try:
            out_path.relative_to(cwd)
        except ValueError:
            raise click.UsageError("Output path must be within the current directory") from None
        _write_file_atomic(out_path, report_content)
        err_console.print(f"Report written to [green]{output}[/green]")
    else:
        click.echo(report_content)


@cli.command()
@click.option("--org", "org_id", help="Organization ID to scan")
@click.option("--folder", "folder_id", help="Folder ID to scan")
@click.option("--project", "project_ids", multiple=True, help="Specific project ID(s)")
@click.option("--service", help="Filter by service")
@click.option("--warning", type=float, default=70.0, help="Warning threshold %")
@click.option("--critical", type=float, default=90.0, help="Critical threshold %")
@click.option("--pubsub-topic", help="Pub/Sub topic for alerts")
def check(
    org_id: str | None,
    folder_id: str | None,
    project_ids: tuple[str, ...],
    service: str | None,
    warning: float,
    critical: float,
    pubsub_topic: str | None,
) -> None:
    """Check quotas against thresholds and optionally alert.

    Exit codes:
      0 = All quotas OK
      1 = Warnings found
      2 = Critical issues found
    """
    if not (org_id or folder_id or project_ids):
        raise click.UsageError("Must specify --org, --folder, or --project")

    with console.status("Discovering projects..."):
        discovery = ProjectDiscovery()
        projects = discovery.list_projects(
            org_id=org_id,
            folder_id=folder_id,
            project_ids=list(project_ids) if project_ids else None,
        )

    with console.status(f"Fetching quotas for {len(projects)} projects..."):
        quotas = get_quotas_for_projects(projects, service_filter=service)

    config = ThresholdConfig(warning=warning, critical=critical)
    alerter = QuotaAlerter(pubsub_topic=pubsub_topic, config=config)
    alerts, published = alerter.check_and_alert(quotas)

    summary = format_alerts_summary(alerts)
    console.print(summary)

    if pubsub_topic and alerts:
        console.print(f"\n[dim]Published {published} alerts to {pubsub_topic}[/dim]")

    if not alerts:
        console.print("[green]✓ All quotas within thresholds[/green]")
    _exit_for_alerts(alerts)


@cli.command()
@click.option("--org", "org_id", help="Organization ID")
@click.option("--folder", "folder_id", help="Folder ID")
def list_projects(org_id: str | None, folder_id: str | None) -> None:
    """List projects in an organization or folder."""
    if not (org_id or folder_id):
        raise click.UsageError("Must specify --org or --folder")

    with console.status("Discovering projects..."):
        discovery = ProjectDiscovery()
        projects = discovery.list_projects(org_id=org_id, folder_id=folder_id)

    table = Table(title="Discovered Projects")
    table.add_column("Project ID", style="cyan")

    for project_id in sorted(projects):
        table.add_row(project_id)

    console.print(table)
    console.print(f"\nTotal: [cyan]{len(projects)}[/cyan] projects")


@cli.command()
@click.option("--org", "org_id", help="Organization ID to scan")
@click.option("--folder", "folder_id", help="Folder ID to scan")
@click.option("--project", "project_ids", multiple=True, help="Specific project ID(s)")
@click.option(
    "--template",
    type=click.Path(exists=True),
    required=True,
    help="Path to quota cost template (YAML/JSON)",
)
@click.option("--multiplier", type=int, default=1, help="Number of units to simulate")
@click.option("--region", help="Region to deploy to (needed for regional quota costs)")
@click.option("--zone", help="Zone to deploy to (needed for zonal quota costs)")
@click.option("--warning", type=float, default=70.0, help="Warning threshold %")
@click.option("--critical", type=float, default=90.0, help="Critical threshold %")
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["markdown", "json", "csv"]),
    default="markdown",
    help="Output format",
)
@click.option("--pubsub-topic", help="Pub/Sub topic for alerts")
def simulate(
    org_id: str | None,
    folder_id: str | None,
    project_ids: tuple[str, ...],
    template: str,
    multiplier: int,
    region: str | None,
    zone: str | None,
    warning: float,
    critical: float,
    output_format: str,
    pubsub_topic: str | None,
) -> None:
    """Simulate quota impact of deploying resources."""

    if not (org_id or folder_id or project_ids):
        raise click.UsageError("Must specify --org, --folder, or --project")

    if multiplier < 0:
        raise click.UsageError("Multiplier must be >= 0")

    with err_console.status("Loading template..."):
        cost_template = load_template(template)

    with err_console.status("Discovering projects..."):
        discovery = ProjectDiscovery()
        projects = discovery.list_projects(
            org_id=org_id,
            folder_id=folder_id,
            project_ids=list(project_ids) if project_ids else None,
        )

    with err_console.status(f"Fetching quotas for {len(projects)} projects..."):
        quotas = get_quotas_for_projects(projects)

    with err_console.status("Simulating quotas..."):
        try:
            simulated_quotas = simulate_quotas(
                quotas, cost_template, multiplier, region=region, zone=zone
            )
        except ValueError as e:
            raise click.UsageError(str(e)) from e

    for key in find_unmatched_keys(quotas, cost_template):
        click.echo(f"Warning: template key {key!r} matches no quota and was ignored", err=True)

    reporter = QuotaReporter(simulated_quotas)
    report_content = reporter.generate(
        output_format=output_format,  # type: ignore[arg-type]  # Click validates against choices; value is always a valid Literal["markdown","json","csv"]
        threshold=0.0,
    )
    click.echo(report_content)

    # Check thresholds
    config = ThresholdConfig(warning=warning, critical=critical)
    alerter = QuotaAlerter(pubsub_topic=pubsub_topic, config=config)
    alerts, published = alerter.check_and_alert(simulated_quotas)

    # Display summary on stderr so stdout remains pure, pipeable report output
    summary = format_alerts_summary(alerts)
    err_console.print(summary)

    if pubsub_topic and alerts:
        err_console.print(f"\n[dim]Published {published} alerts to {pubsub_topic}[/dim]")

    if not alerts:
        err_console.print("[green]✓ All projected quotas within thresholds[/green]")
    _exit_for_alerts(alerts)


@cli.group()
def discover() -> None:
    """Automated workflows to discover true GCP quota costs."""
    pass


@discover.command()
@click.option("--project", required=True, help="Target GCP project ID")
@click.option("--zone", default="us-central1-c", help="GCP zone to deploy in")
@click.option("--cluster-name", default="quota-discovery-test", help="Name prefix of temp cluster")
@click.option("--machine-type", default="n4-standard-2", help="Node machine type")
@click.option("--num-nodes", type=int, default=3, help="Number of nodes")
@click.option(
    "--settle-timeout",
    type=click.IntRange(min=1),
    default=30,
    help="Minutes to wait for usage metrics to settle",
)
@click.option("--out", default="gke_costs.yaml", help="Output YAML file path")
def gke(
    project: str,
    zone: str,
    cluster_name: str,
    machine_type: str,
    num_nodes: int,
    settle_timeout: int,
    out: str,
) -> None:
    """Discover quota costs by deploying and tearing down a GKE cluster."""
    import yaml

    from gcp_quota_reporter.workflows.gke_discovery import run_gke_discovery

    console.print(f"[bold]Starting GKE Quota Discovery in {project}[/bold]")
    console.print("This process takes 20-50 minutes. DO NOT INTERRUPT.")

    try:
        # Pass a lambda/closure that binds the cli's internal fetch logic
        diff = run_gke_discovery(
            project_id=project,
            zone=zone,
            cluster_name=cluster_name,
            machine_type=machine_type,
            num_nodes=num_nodes,
            get_quotas_func=get_quotas_for_projects,
            settle_timeout_seconds=settle_timeout * 60,
        )

        output_data = {"resources": diff}

        out_path = Path(out).resolve()
        cwd = Path.cwd().resolve()
        try:
            out_path.relative_to(cwd)
        except ValueError:
            raise click.UsageError("Output path must be within the current directory") from None

        _write_file_atomic(out_path, yaml.dump(output_data, default_flow_style=False))

        console.print(f"[green]✓ Discovery complete. Results saved to {out}[/green]")

    except Exception as e:
        console.print(f"[red]Error during discovery workflow: {e}[/red]")
        sys.exit(1)


if __name__ == "__main__":
    cli()
