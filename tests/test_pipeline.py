from datetime import UTC, datetime, timedelta

from app.models import ResearchRequest
from app.pipeline import build_research_graph


class FakeGitHub:
    @staticmethod
    def build_queries(query, language, license_name):
        return ["agent test", "agent"]

    @staticmethod
    def search(query, language, license_name, max_results, include_archived, queries=None):
        return [{
            "full_name": "example/demo-agent",
            "html_url": "https://github.com/example/demo-agent",
            "description": "An agent with tool integrations and planning",
            "language": "Python",
            "license": {"spdx_id": "Apache-2.0"},
            "stargazers_count": 50,
            "forks_count": 5,
            "pushed_at": (datetime.now(UTC) - timedelta(days=15)).isoformat(),
            "updated_at": datetime.now(UTC).isoformat(),
            "archived": False,
        }]

    @staticmethod
    def enrich(repositories):
        return [{**repo, "readme": "# Agent\nTools, planning, memory, Docker, Python SDK."} for repo in repositories]


def test_pipeline_runs_all_stages_and_returns_report():
    graph = build_research_graph(FakeGitHub())
    result = graph.invoke({
        "request": ResearchRequest(query="Python research agent").model_dump(mode="json")
    })
    report = result["report"]

    assert report["query"] == "Python research agent"
    assert report["search_queries"] == ["agent test", "agent"]
    assert len(report["candidates"]) == 1
    assert report["candidates"][0]["name"] == "example/demo-agent"
    assert len(report["stage_log"]) == 5
    assert report["candidates"][0]["criteria"][0]["evidence"][0]["source_url"].startswith("https://github.com/")
