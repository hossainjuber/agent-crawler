from datetime import UTC, datetime, timedelta

from app.models import RubricWeights
from app.scoring import score_candidates


def repository(**overrides):
    value = {
        "full_name": "sample/agent",
        "html_url": "https://github.com/sample/agent",
        "description": "A tool calling agent with planning and memory",
        "language": "Python",
        "license": {"spdx_id": "MIT", "url": "https://api.github.com/licenses/mit"},
        "stargazers_count": 120,
        "forks_count": 15,
        "pushed_at": (datetime.now(UTC) - timedelta(days=10)).isoformat(),
        "updated_at": datetime.now(UTC).isoformat(),
        "archived": False,
        "issue_sample": {"sample_size": 20, "closed": 15},
        "topics": ["agents"],
        "readme": (
            "# Agent\n\nSupports tools and multi-step planning with persistent memory.\n"
            "Human-in-the-loop approval is available. Python SDK and Docker deployment.\n"
            "See documentation and pricing for the cloud-hosted service."
        ),
    }
    value.update(overrides)
    return value


def test_scoring_is_bounded_and_includes_cited_evidence():
    [candidate] = score_candidates([repository()], RubricWeights())

    assert 0 <= candidate.score <= 5
    assert candidate.evidence_coverage == 1
    assert candidate.confidence > 0
    assert all(
        evidence.source_url.startswith("https://")
        for criterion in candidate.criteria
        for evidence in criterion.evidence
    )
    capability = next(item for item in candidate.criteria if item.key == "capability")
    assert capability.score == 5
    assert any("Human-in-the-loop" in item.claim for item in capability.evidence)


def test_missing_readme_does_not_invent_capability_or_documentation_score():
    [candidate] = score_candidates([repository(readme=None)], RubricWeights())
    criteria = {item.key: item for item in candidate.criteria}

    assert criteria["capability"].score is None
    assert criteria["developer_experience"].score is None
    assert candidate.evidence_coverage < 1
    assert any("README" in item for item in candidate.limitations)


def test_unknown_license_is_not_reported_as_open_source():
    [candidate] = score_candidates([repository(license=None)], RubricWeights())
    criterion = next(item for item in candidate.criteria if item.key == "cost_and_licensing")

    assert candidate.license is None
    assert any("No recognized SPDX" in item.claim for item in criterion.evidence)
    assert any("verify licensing" in item for item in candidate.limitations)


def test_custom_weights_are_normalized_and_evidence_gaps_reduce_coverage():
    weights = RubricWeights(
        capability=70,
        maturity=10,
        developer_experience=10,
        cost_and_licensing=10,
    )
    [candidate] = score_candidates([repository(license=None)], weights)
    criteria = {item.key: item for item in candidate.criteria}

    assert criteria["capability"].weight == 70
    assert criteria["maturity"].weight == 10
    assert criteria["cost_and_licensing"].evidence_coverage < 1
    assert candidate.evidence_coverage < 1
