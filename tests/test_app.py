from fastapi.testclient import TestClient

from app.main import create_app
from app.pipeline import build_research_graph
from app.store import ReportStore


class EmptyGitHub:
    @staticmethod
    def build_queries(query, language, license_name):
        return ["agent"]

    @staticmethod
    def search(query, language, license_name, max_results, include_archived, queries=None):
        return []

    @staticmethod
    def enrich(repositories):
        return repositories


def test_home_static_assets_and_health_endpoint():
    client = TestClient(create_app(build_research_graph(EmptyGitHub())))

    assert client.get("/").status_code == 200
    assert "Agent Crawler" in client.get("/").text
    assert client.get("/assets.css").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}


def test_research_api_persists_and_retrieves_a_structured_report(tmp_path):
    store = ReportStore(tmp_path / "reports.sqlite3")
    client = TestClient(create_app(build_research_graph(EmptyGitHub()), store))
    response = client.post("/api/research", json={"query": "Python agent"})

    assert response.status_code == 200
    report = response.json()
    assert report["query"] == "Python agent"
    assert report["candidates"] == []
    assert len(report["stage_log"]) == 5
    assert client.get("/api/reports").json()[0]["run_id"] == report["run_id"]
    assert client.get(f"/api/reports/{report['run_id']}").json() == report


def test_research_api_rejects_malformed_language_filter():
    client = TestClient(create_app(build_research_graph(EmptyGitHub())))
    response = client.post(
        "/api/research",
        json={"query": "Python agent", "language": "Python language:Java"},
    )

    assert response.status_code == 422
