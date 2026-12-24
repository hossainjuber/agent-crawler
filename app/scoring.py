from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

from app.github import parse_github_datetime
from app.models import CandidateResult, CriterionResult, Evidence, RubricWeights


RUBRIC_VERSION = "v1.0"
CRITERIA = (
    ("capability", "Capability & autonomy"),
    ("maturity", "Maturity & reliability"),
    ("developer_experience", "Developer experience"),
    ("cost_and_licensing", "Cost & licensing"),
)

CAPABILITY_SIGNALS = (
    (r"\btools?\b|tool calling|function calling|integrations?|mcp\b", "Tool use and integrations"),
    (r"\bplanning\b|multi[- ]step|task decomposition|orchestrat", "Planning and multi-step execution"),
    (r"\bmemory\b|persistent state|state persistence|checkpoints?", "Memory or persistent state"),
    (r"human[- ]in[- ]the[- ]loop|human approval|approval gate|human oversight", "Human-in-the-loop controls"),
)
DX_SIGNALS = (
    (r"documentation|getting started|quickstart|installation|install", "Setup and documentation"),
    (r"\bpython\b|\btypescript\b|\bjavascript\b|sdk", "Language SDK or examples"),
    (r"\bdocker\b|docker-compose|kubernetes|deploy(?:ment)?|self-host", "Deployment guidance"),
)
PRICING_SIGNALS = (
    (r"pricing|per[- ]token|per[- ]request|subscription|free tier|paid plan", "Pricing information"),
    (r"cloud[- ]hosted|hosted service|managed service|saas", "Hosted offering information"),
)
PERMISSIVE_LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD"}
COPYLEFT_LICENSES = {"GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0", "MPL-2.0", "AGPL-3.0"}


def _excerpt(text: str, pattern: str, limit: int = 240) -> str:
    for line in text.splitlines():
        if re.search(pattern, line, re.IGNORECASE):
            cleaned = re.sub(r"[#>*`_\[\]()]", "", line).strip()
            if cleaned:
                return cleaned[:limit]
    return "Signal present in repository metadata."


def _signal_source(
    pattern: str,
    readme: str | None,
    summary: str,
    readme_url: str,
    repo_url: str,
) -> tuple[str, str, str]:
    if readme is not None and re.search(pattern, readme, re.IGNORECASE):
        return readme, readme_url, "readme"
    return summary, repo_url, "repository"


def _evidence(
    claim: str,
    excerpt: str,
    url: str,
    source_type: str,
    observed_at: datetime,
    confidence: float,
) -> Evidence:
    return Evidence(
        claim=claim,
        excerpt=excerpt,
        source_url=url,
        source_type=source_type,
        observed_at=observed_at,
        confidence=confidence,
    )


def _license_value(repo: dict[str, Any]) -> tuple[str | None, str | None]:
    license_data = repo.get("license")
    if isinstance(license_data, dict):
        name = license_data.get("spdx_id")
        if isinstance(name, str) and name not in {"NOASSERTION", ""}:
            return name, license_data.get("url")
    return None, None


def _score_candidate(repo: dict[str, Any], weights: RubricWeights) -> CandidateResult:
    now = datetime.now(UTC)
    url = str(repo.get("html_url") or "")
    full_name = str(repo.get("full_name") or "Unknown repository")
    readme = repo.get("readme") if isinstance(repo.get("readme"), str) else None
    description = str(repo.get("description") or "")
    language = repo.get("language") if isinstance(repo.get("language"), str) else None
    stars = max(0, int(repo.get("stargazers_count") or 0))
    pushed_at = parse_github_datetime(repo.get("pushed_at"))
    updated_at = parse_github_datetime(repo.get("updated_at"))
    license_name, license_url = _license_value(repo)
    topics = repo.get("topics") if isinstance(repo.get("topics"), list) else []
    summary = " ".join([description, " ".join(str(topic) for topic in topics)])
    signals_text = "\n".join(part for part in (summary, readme or "") if part)
    source_readme_url = repo.get("readme_url")
    readme_url = (
        source_readme_url
        if isinstance(source_readme_url, str)
        else f"{url}/blob/HEAD/README.md"
    )
    repo_url = url
    evidence: dict[str, list[Evidence]] = {key: [] for key, _ in CRITERIA}
    components: dict[str, list[tuple[float, float]]] = {key: [] for key, _ in CRITERIA}
    explanations: dict[str, list[str]] = {key: [] for key, _ in CRITERIA}

    if readme is not None:
        for pattern, label in CAPABILITY_SIGNALS:
            found = re.search(pattern, signals_text, re.IGNORECASE) is not None
            source_text, source_url, source_type = _signal_source(
                pattern, readme, summary, readme_url, repo_url
            )
            excerpt = _excerpt(source_text, pattern) if found else "Not explicitly documented in the inspected project description or README."
            evidence["capability"].append(_evidence(
                f"{label} ({1.25 if found else 0:.2f}/1.25 points)"
                if found else f"No explicit documentation found for {label.lower()} (0/1.25 points)",
                excerpt,
                source_url,
                source_type,
                now,
                0.78 if found else 0.60,
            ))
            components["capability"].append((1.25 if found else 0.0, 1.25))
        explanations["capability"].append(
            "Each of four documented signals (tool use, planning, persistent memory/state, human approval controls) is worth 1.25/5. "
            "A zero means the inspected README did not document that signal, not proof the feature is absent."
        )
    elif summary:
        explanations["capability"].append("README unavailable; capability claims cannot be scored reliably.")

    if pushed_at:
        days = max(0, (now - pushed_at).days)
        activity_score = 2.0 if days <= 90 else 1.5 if days <= 365 else 0.8 if days <= 730 else 0.2
        evidence["maturity"].append(_evidence(
            "Last repository push",
            f"Last pushed {days} days ago ({pushed_at.date().isoformat()}); recency earned {activity_score:.2f}/2.00 points.",
            repo_url,
            "repository",
            now,
            0.95,
        ))
        components["maturity"].append((activity_score, 2.0))
    if isinstance(repo.get("stargazers_count"), int):
        adoption_score = min(1.25, math.log10(stars + 1) * (1.25 / 3))
        evidence["maturity"].append(_evidence(
            "GitHub stars (adoption proxy, not proof of reliability)",
            f"{stars:,} GitHub stars; adoption proxy earned {adoption_score:.2f}/1.25 points.",
            repo_url,
            "repository",
            now,
            0.95,
        ))
        components["maturity"].append((adoption_score, 1.5))
    forks = repo.get("forks_count")
    if isinstance(forks, int):
        fork_score = min(0.5, math.log10(forks + 1) * (0.5 / 2))
        evidence["maturity"].append(_evidence(
            "GitHub forks (community activity proxy)",
            f"{forks:,} forks; community proxy earned {fork_score:.2f}/0.50 points.",
            repo_url,
            "repository",
            now,
            0.90,
        ))
        components["maturity"].append((fork_score, 0.5))
    issue_sample = repo.get("issue_sample")
    if isinstance(issue_sample, dict):
        sample_size = issue_sample.get("sample_size")
        closed = issue_sample.get("closed")
        if isinstance(sample_size, int) and sample_size > 0 and isinstance(closed, int):
            closed = min(max(closed, 0), sample_size)
            close_rate = closed / sample_size
            evidence["maturity"].append(_evidence(
                "Recent issue closure fraction (not proof of resolution)",
                f"{closed}/{sample_size} non-PR issues closed in the latest sampled issues; "
                f"closure fraction {close_rate:.0%}. This is not a measure of issue resolution quality.",
                f"{repo_url}/issues",
                "repository",
                now,
                0.85,
            ))
            components["maturity"].append((close_rate * 0.75, 0.75))
    archived = repo.get("archived")
    if isinstance(archived, bool):
        status_score = 0.0 if archived else 0.5
        evidence["maturity"].append(_evidence(
            "Repository archive status",
            ("Repository is archived; 0/0.50 points." if archived
             else "Repository is not marked archived; 0.50/0.50 points."),
            repo_url,
            "repository",
            now,
            0.98,
        ))
        components["maturity"].append((status_score, 0.5))
    explanations["maturity"].append(
        "Maintenance recency is worth 2 points (2/1.5/0.8/0.2 for pushes within 90/365/730 days or older); "
        "stars earn min(1.25, 1.25/3×log10(stars+1)), forks min(0.5, 0.25×log10(forks+1)), sampled issue "
        "closure fraction contributes up to 0.75, and an unarchived repository earns 0.5. Observed submetrics "
        "are normalized to 0–5. A closed issue is not necessarily resolved; enterprise adoption and guardrail "
        "effectiveness are not inferred."
    )

    if readme is not None:
        for pattern, label in DX_SIGNALS:
            found = re.search(pattern, signals_text, re.IGNORECASE) is not None
            source_text, source_url, source_type = _signal_source(
                pattern, readme, summary, readme_url, repo_url
            )
            evidence["developer_experience"].append(_evidence(
                f"{label} ({5 / 3 if found else 0:.2f}/1.67 points)"
                if found else f"No explicit documentation found for {label.lower()} (0/1.67 points)",
                _excerpt(source_text, pattern) if found else "Not explicitly documented in the inspected project description or README.",
                source_url,
                source_type,
                now,
                0.78 if found else 0.60,
            ))
            components["developer_experience"].append((5 / 3 if found else 0.0, 5 / 3))
        explanations["developer_experience"].append(
            "Setup documentation, SDK/language examples, and deployment guidance each contribute one third of the 5-point criterion. "
            "A zero means the inspected README did not document the signal."
        )
    else:
        explanations["developer_experience"].append("README unavailable; developer setup cannot be assessed.")

    if license_name:
        license_score = 3.5 if license_name in PERMISSIVE_LICENSES else 3.0 if license_name in COPYLEFT_LICENSES else 2.5
        license_claim = f"Declared license: {license_name}; {license_score:.2f}/3.50 licensing points."
        evidence["cost_and_licensing"].append(_evidence(
            license_claim,
            license_claim,
            str(license_url or repo_url),
            "repository",
            now,
            0.98,
        ))
        components["cost_and_licensing"].append((license_score, 3.5))
    else:
        evidence["cost_and_licensing"].append(_evidence(
            "No recognized SPDX license in GitHub metadata",
            "GitHub did not report a recognized repository license; this does not establish that the project is unlicensed.",
            repo_url,
            "repository",
            now,
            0.82,
        ))
        explanations["cost_and_licensing"].append("License is unknown; inspect the project terms before use.")

    pricing_text = "\n".join(part for part in (summary, readme or "") if part)
    pricing_found = False
    for pattern, label in PRICING_SIGNALS:
        found = bool(pricing_text) and re.search(pattern, pricing_text, re.IGNORECASE) is not None
        if found:
            pricing_found = True
            source_text, source_url, source_type = _signal_source(
                pattern, readme, summary, readme_url, repo_url
            )
            evidence["cost_and_licensing"].append(_evidence(
                f"{label} (0.75/0.75 points)",
                _excerpt(source_text, pattern),
                source_url,
                source_type,
                now,
                0.70,
            ))
            components["cost_and_licensing"].append((0.75, 0.75))
            break
    if not pricing_found and readme is not None:
        evidence["cost_and_licensing"].append(_evidence(
            "No pricing or hosted-service terms identified in the inspected documentation (0/0.75 points)",
            "No pricing or hosted-service information was found in the repository description or inspected README; this does not prove no paid offering exists.",
            readme_url,
            "readme",
            now,
            0.55,
        ))
        components["cost_and_licensing"].append((0.0, 0.75))
    if not any(item.claim.startswith("Hosted offering") or item.claim.startswith("Pricing")
               for item in evidence["cost_and_licensing"]):
        explanations["cost_and_licensing"].append(
            "No current hosted pricing information was identified; self-hosting still has operating costs."
        )
    explanations["cost_and_licensing"].append(
        "License contributes up to 3.5 points (permissive 3.5, copyleft 3.0, other recognized licenses 2.5); "
        "documented hosted pricing contributes 0.75. Missing signals reduce evidence coverage, not the score by assumption. "
        "This is not legal advice or a total-cost-of-ownership estimate."
    )

    raw_weights = weights.model_dump()
    weight_total = sum(raw_weights.values())
    weight_values = {key: value * 100 / weight_total for key, value in raw_weights.items()}
    criteria: list[CriterionResult] = []
    available_weight = 0.0
    weighted_score = 0.0
    confidence_numerator = 0.0
    confidence_denominator = 0.0
    expected_points = {
        "capability": 5.0,
        "maturity": 5.0,
        "developer_experience": 5.0,
        "cost_and_licensing": 4.25,
    }
    for key, label in CRITERIA:
        parts = components[key]
        observed_points = sum(max_points for _, max_points in parts)
        criterion_coverage = min(1.0, observed_points / expected_points[key])
        criterion_score = (
            sum(score for score, _ in parts) / observed_points * 5
            if parts else None
        )
        weight = weight_values[key]
        if criterion_score is not None and weight > 0:
            effective_weight = weight * criterion_coverage
            available_weight += effective_weight
            weighted_score += criterion_score * effective_weight
            criterion_evidence = evidence[key]
            avg_confidence = (
                sum(item.confidence for item in criterion_evidence) / len(criterion_evidence)
                if criterion_evidence else 0
            )
            confidence_numerator += avg_confidence * effective_weight
            confidence_denominator += effective_weight
        criteria.append(CriterionResult(
            key=key,
            label=label,
            weight=weight,
            score=round(criterion_score, 2) if criterion_score is not None else None,
            evidence_coverage=round(criterion_coverage, 2),
            rationale=" ".join(explanations[key]),
            evidence=evidence[key],
        ))
    total_weight = sum(weight_values.values())
    coverage = available_weight / total_weight if total_weight else 0
    score = weighted_score / available_weight if available_weight else None
    confidence = (
        confidence_numerator / confidence_denominator * coverage
        if confidence_denominator else 0
    )
    limitations = []
    if readme is None:
        limitations.append("README was not available; capability and documentation evidence is incomplete.")
    if not license_name:
        limitations.append("No recognized license was found in GitHub metadata; verify licensing directly.")
    if not isinstance(repo.get("issue_sample"), dict):
        limitations.append("No recent non-PR issue sample was available; issue-closure evidence is omitted.")
    else:
        limitations.append("Issue closure fraction is based on up to 100 recent issues and is not a resolution-quality measure.")
    limitations.extend([
        "Repository activity and stars are proxies, not independent reliability or adoption audits.",
        "Issue resolution rate, enterprise adoption, and safety-guardrail effectiveness were not independently verified.",
        "Community sentiment and token efficiency are not scored.",
    ])
    return CandidateResult(
        name=full_name,
        url=url,
        description=description,
        language=language,
        license=license_name,
        stars=stars,
        last_updated=updated_at or pushed_at,
        score=round(score, 2) if score is not None else None,
        confidence=round(confidence, 2),
        evidence_coverage=round(coverage, 2),
        criteria=criteria,
        limitations=limitations,
    )


def score_candidates(repositories: list[dict[str, Any]], weights: RubricWeights) -> list[CandidateResult]:
    candidates = [_score_candidate(repo, weights) for repo in repositories]
    return sorted(
        candidates,
        key=lambda candidate: (
            candidate.score is not None,
            candidate.score if candidate.score is not None else -1,
            candidate.confidence,
        ),
        reverse=True,
    )
