"""Tests for simulator module."""

import pytest

from gcp_quota_reporter.models import QuotaCostTemplate, QuotaInfo
from gcp_quota_reporter.simulator import find_unmatched_keys, load_template, simulate_quotas


@pytest.fixture
def sample_quotas():
    return [
        QuotaInfo(
            project_id="test",
            service="compute.googleapis.com",
            quota_id="CPUS",
            name="CPUs",
            quota_type="allocation",
            scope="global",
            limit=100.0,
            usage=50.0,
            unit="1",
        ),
        QuotaInfo(
            project_id="test",
            service="compute.googleapis.com",
            quota_id="NETWORKS",
            name="Networks",
            quota_type="allocation",
            scope="global",
            limit=10.0,
            usage=2.0,
            unit="1",
        ),
    ]


def test_load_template_json(tmp_path):
    f = tmp_path / "test.json"
    f.write_text('{"resources": {"CPUS": 10, "NETWORKS": 1}}')
    template = load_template(f)
    assert template.resources["CPUS"] == 10
    assert template.resources["NETWORKS"] == 1


def test_load_template_yaml(tmp_path):
    f = tmp_path / "test.yaml"
    f.write_text('resources:\n  "compute.googleapis.com/CPUS": 20\n')
    template = load_template(f)
    assert template.resources["compute.googleapis.com/CPUS"] == 20


def test_simulate_quotas_logic(sample_quotas):
    template = QuotaCostTemplate(
        resources={
            "CPUS": 10,  # matches quota_id
            "compute.googleapis.com/NETWORKS": 2,  # matches service/quota_id
        }
    )

    simulated = simulate_quotas(sample_quotas, template, multiplier=3)

    # 50 + (10 * 3) = 80
    assert simulated[0].projected_usage == 80.0
    assert simulated[0].projected_usage_percent == 80.0

    # 2 + (2 * 3) = 8
    assert simulated[1].projected_usage == 8.0
    assert simulated[1].projected_usage_percent == 80.0


def test_simulate_quotas_negative_multiplier(sample_quotas):
    template = QuotaCostTemplate(resources={"CPUS": 10})
    with pytest.raises(ValueError, match="Multiplier must be greater than or equal to 0"):
        simulate_quotas(sample_quotas, template, multiplier=-1)


def test_load_template_file_not_found():
    with pytest.raises(ValueError, match="Template file not found"):
        load_template("/nonexistent/path.yaml")


def test_load_template_yaml_non_dict(tmp_path):
    f = tmp_path / "bad.yaml"
    f.write_text("- just\n- a\n- list\n")
    with pytest.raises(ValueError, match="YAML template must be a dictionary"):
        load_template(f)


def test_load_template_invalid_yaml(tmp_path):
    f = tmp_path / "broken.yaml"
    f.write_text("{{invalid yaml content")
    with pytest.raises(ValueError, match="Failed to parse template"):
        load_template(f)


def _cpus(**overrides) -> QuotaInfo:
    fields = {
        "project_id": "test",
        "service": "compute.googleapis.com",
        "quota_id": "CPUS-per-project-region",
        "metric": "compute.googleapis.com/cpus",
        "name": "CPUS-per-project-region",
        "quota_type": "allocation",
        "scope": "regional",
        "limit": 100.0,
        "usage": 0.0,
        "unit": "1",
    }
    return QuotaInfo(**{**fields, **overrides})


CPU_TEMPLATE = QuotaCostTemplate(resources={"compute.googleapis.com/CPUS": 10})


def _projected(quotas, **kwargs) -> dict[str, float]:
    return {q.location: q.projected_usage for q in simulate_quotas(quotas, CPU_TEMPLATE, **kwargs)}


def test_metric_key_applies_only_to_target_region():
    quotas = [_cpus(region="us-central1"), _cpus(region="europe-west1")]
    expected = {"us-central1": 10.0, "europe-west1": 0.0}
    assert _projected(quotas, region="us-central1") == expected
    assert _projected(quotas, zone="us-central1-a") == expected


def test_target_region_is_split_from_default_entry():
    quotas = [_cpus(applicable_locations=["us-east1", "us-west1"])]
    assert _projected(quotas, region="us-east1") == {
        "us-east1": 10.0,
        "other locations (1)": 0.0,
    }


def test_ambiguous_or_unknown_location_is_rejected():
    quotas = [_cpus(region="us-central1"), _cpus(region="europe-west1")]
    with pytest.raises(ValueError, match="specify the target region"):
        _projected(quotas)
    with pytest.raises(ValueError, match="no limit for region 'us-centrall'"):
        _projected(quotas, region="us-centrall")


def test_zonal_quota_needs_a_zone():
    quotas = [_cpus(scope="zonal", applicable_locations=["us-east1-b", "us-east1-c"])]
    with pytest.raises(ValueError, match="specify the target zone"):
        _projected(quotas, region="us-east1")
    assert _projected(quotas, zone="us-east1-b")["us-east1-b"] == 10.0


def test_zero_limit_is_breached_but_unlimited_is_not():
    zero = simulate_quotas([_cpus(region="r", limit=0)], CPU_TEMPLATE)[0]
    unlimited = simulate_quotas([_cpus(region="r", limit=0, has_finite_limit=False)], CPU_TEMPLATE)[
        0
    ]
    assert zero.projected_usage_percent == 100.0
    assert unlimited.projected_usage_percent == 0.0


def test_find_unmatched_keys():
    template = QuotaCostTemplate(resources={"compute.googleapis.com/CPUS": 1, "TYPO": 1})
    assert find_unmatched_keys([_cpus()], template) == ["TYPO"]
