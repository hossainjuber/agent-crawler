from __future__ import annotations

import operator
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.github import GitHubProvider
from app.models import ResearchReport, ResearchRequest
from app.scoring import RUBRIC_VERSION, score_candidates


class ResearchState(TypedDict, total=False):
    request: dict[str, Any]
    queries: list[str]
    repositories: list[dict[str, Any]]
    candidates: list[dict[str, Any]]
    report: dict[str, Any]
    stage_log: Annotated[list[str], operator.add]


def build_research_graph(provider: GitHubProvider | None = None):
    github = provider or GitHubProvider()

    def plan_search(state: ResearchState) -> dict[str, Any]:
        request = ResearchRequest.model_validate(state["request"])
        queries = github.build_queries(request.query, request.language, request.license)
        return {"queries": queries, "stage_log": [f"Planned {len(queries)} GitHub search quer{'y' if len(queries) == 1 else 'ies'}." ]}

    def discover(state: ResearchState) -> dict[str, Any]:
        request = ResearchRequest.model_validate(state["request"])
        repositories = github.search(
            query=request.query,
            language=request.language,
            license_name=request.license,
            max_results=request.max_results,
            include_archived=request.include_archived,
            queries=state.get("queries"),
        )
        return {
            "repositories": repositories,
            "stage_log": [f"Discovered {len(repositories)} candidate repositories."],
        }

    def enrich(state: ResearchState) -> dict[str, Any]:
        repositories = github.enrich(state.get("repositories", []))
        return {
            "repositories": repositories,
            "stage_log": [
                f"Retrieved README evidence for {sum(bool(repo.get('readme')) for repo in repositories)} candidates "
                f"and issue samples for {sum(bool(repo.get('issue_sample')) for repo in repositories)} candidates."
            ],
        }

    def evaluate(state: ResearchState) -> dict[str, Any]:
        request = ResearchRequest.model_validate(state["request"])
        candidates = score_candidates(state.get("repositories", []), request.weights)
        return {
            "candidates": [candidate.model_dump(mode="json") for candidate in candidates],
            "stage_log": [f"Scored {len(candidates)} candidates using rubric {RUBRIC_VERSION}."],
        }

    def compile_report(state: ResearchState) -> dict[str, Any]:
        request = ResearchRequest.model_validate(state["request"])
        candidates = state.get("candidates", [])
        repositories = state.get("repositories", [])
        sources = ["GitHub repository search", "GitHub repository metadata"]
        if repositories:
            sources.extend(["GitHub README", "GitHub recent issue samples"])
        report = ResearchReport(
            run_id=str(uuid4()),
            query=request.query,
            search_queries=state.get("queries", []),
            generated_at=datetime.now(UTC),
            rubric_version=RUBRIC_VERSION,
            sources_queried=sources,
            stage_log=state.get("stage_log", []) + ["Compiled evidence-backed ranked report."],
            candidates=candidates,
            limitations=[
                "Search currently covers public GitHub repositories only; it is not a comprehensive web search.",
                "Scores are heuristic decision support, not certification or a guarantee of agent quality.",
                "Issue resolution rate, enterprise adoption, hosted pricing completeness, and safety effectiveness may require direct verification.",
            ],
        )
        return {"report": report.model_dump(mode="json")}

    graph = StateGraph(ResearchState)
    graph.add_node("plan_search", plan_search)
    graph.add_node("discover", discover)
    graph.add_node("enrich", enrich)
    graph.add_node("evaluate", evaluate)
    graph.add_node("compile_report", compile_report)
    graph.add_edge(START, "plan_search")
    graph.add_edge("plan_search", "discover")
    graph.add_edge("discover", "enrich")
    graph.add_edge("enrich", "evaluate")
    graph.add_edge("evaluate", "compile_report")
    graph.add_edge("compile_report", END)
    return graph.compile()


def run_research(request: ResearchRequest, graph: Any | None = None) -> ResearchReport:
    workflow = graph or build_research_graph()
    result = workflow.invoke({"request": request.model_dump(mode="json")})
    return ResearchReport.model_validate(result["report"])
