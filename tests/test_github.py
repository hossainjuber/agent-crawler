import base64

from app.github import GitHubProvider


def test_query_builder_applies_language_and_license_filters():
    queries = GitHubProvider.build_queries(
        "Find browser automation agents",
        language="Python",
        license_name="MIT",
    )

    assert len(queries) >= 1
    assert "agent" in queries[0]
    assert "browser" in queries[0]
    assert all("language:Python" in query for query in queries)
    assert all("license:mit" in query for query in queries)
    assert all("fork:false" in query for query in queries)
    assert "in:name,description" in queries[0]
    assert "in:name,description,readme" in queries[-1]


def test_catalogue_repositories_are_not_agent_candidates():
    assert GitHubProvider._is_catalogue({"name": "awesome-python"})
    assert GitHubProvider._is_catalogue({"name": "agents", "description": "A curated list of projects"})
    assert not GitHubProvider._is_catalogue({"name": "agent-framework", "description": "Agent orchestration library"})


def test_archived_filter_can_be_disabled(monkeypatch):
    provider = GitHubProvider()
    queries = []

    def fake_get(path, params=None):
        queries.append(params["q"])
        return {"items": []}

    monkeypatch.setattr(provider, "_get", fake_get)
    provider.search(
        query="Python agent framework",
        language=None,
        license_name=None,
        max_results=5,
        include_archived=True,
    )

    assert queries
    assert all("archived:false" not in query for query in queries)


def test_enrichment_decodes_readme_and_excludes_pull_requests_from_issue_sample(monkeypatch):
    class Response:
        status_code = 200
        headers = {}
        reason_phrase = "OK"

        def __init__(self, path):
            self.path = path

        def json(self):
            if self.path.endswith("/readme"):
                return {
                    "content": base64.b64encode(b"# Browser Agent").decode(),
                    "html_url": "https://github.com/acme/browser-agent/blob/main/README.md",
                }
            return [
                {"state": "closed"},
                {"state": "open"},
                {"state": "closed", "pull_request": {"url": "https://api.github.com/pulls/3"}},
            ]

    def fake_get(url, **kwargs):
        return Response(url)

    monkeypatch.setattr("app.github.httpx.get", fake_get)
    [repository] = GitHubProvider().enrich([{
        "full_name": "acme/browser-agent",
        "name": "browser-agent",
    }])

    assert repository["readme"] == "# Browser Agent"
    assert repository["readme_url"] == "https://github.com/acme/browser-agent/blob/main/README.md"
    assert repository["issue_sample"] == {"sample_size": 2, "closed": 1}


def test_transient_server_errors_are_retried_with_a_bounded_attempt_count(monkeypatch):
    class Response:
        def __init__(self, status_code):
            self.status_code = status_code
            self.headers = {}
            self.reason_phrase = "Service Unavailable"

        @staticmethod
        def json():
            return {"ok": True}

    responses = iter([Response(503), Response(200)])
    calls = []

    def fake_get(*args, **kwargs):
        calls.append(True)
        return next(responses)

    monkeypatch.setattr("app.github.httpx.get", fake_get)
    monkeypatch.setattr("app.github.time.sleep", lambda _: None)

    assert GitHubProvider()._get("/test") == {"ok": True}
    assert len(calls) == 2
