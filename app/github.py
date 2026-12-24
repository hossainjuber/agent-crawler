from __future__ import annotations

import base64
import binascii
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx


GITHUB_API = "https://api.github.com"
USER_AGENT = "AgentCrawler/0.1 (+https://github.com/)"
STOP_WORDS = {
    "a", "an", "and", "are", "best", "find", "for", "i", "in", "of", "on",
    "or", "please", "that", "the", "to", "with", "which", "who",
}


class GitHubProviderError(RuntimeError):
    """A public GitHub API request failed or was rate limited."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GitHubProvider:
    def __init__(self, token: str | None = None, timeout: float = 15) -> None:
        self.token = token if token is not None else os.getenv("GITHUB_TOKEN")
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        response: httpx.Response | None = None
        for attempt in range(3):
            try:
                response = httpx.get(
                    f"{GITHUB_API}{path}",
                    params=params,
                    headers=self._headers(),
                    timeout=self.timeout,
                )
            except httpx.HTTPError as exc:
                if attempt < 2:
                    time.sleep(0.25 * (2 ** attempt))
                    continue
                raise GitHubProviderError(f"GitHub API request failed after retries: {exc}") from exc
            if response.status_code not in {500, 502, 503, 504} or attempt == 2:
                break
            time.sleep(0.25 * (2 ** attempt))
        if response is None:
            raise GitHubProviderError("GitHub API request failed without a response.")

        if response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0":
            reset = response.headers.get("X-RateLimit-Reset")
            reset_text = f" Retry after Unix timestamp {reset}." if reset else ""
            raise GitHubProviderError(
                "GitHub API rate limit reached. Set GITHUB_TOKEN to raise the limit."
                f"{reset_text}"
            )
        if response.status_code >= 400:
            try:
                body = response.json()
            except ValueError:
                body = {}
            detail = body.get("message", response.reason_phrase) if isinstance(body, dict) else response.reason_phrase
            raise GitHubProviderError(
                f"GitHub API returned HTTP {response.status_code}: {detail}",
                status_code=response.status_code,
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub API returned a response that was not valid JSON.") from exc
        if not isinstance(data, (dict, list)):
            raise GitHubProviderError("GitHub API returned an unexpected response.")
        return data

    @staticmethod
    def build_queries(query: str, language: str | None, license_name: str | None) -> list[str]:
        terms = []
        for raw_term in re.findall(r"[A-Za-z0-9+#.-]+", query):
            term = raw_term.lower()
            if term == "agents":
                term = "agent"
            if term not in STOP_WORDS and len(term) > 1 and term not in terms:
                terms.append(term)
        if "agent" not in terms:
            terms.insert(0, "agent")
        terms = terms[:7]
        base = " ".join(terms)
        qualifiers = ["fork:false", "archived:false"]
        if language:
            qualifiers.append(f"language:{language}")
        if license_name:
            slug = re.sub(r"[^a-zA-Z0-9.-]", "", license_name.lower())
            if slug:
                qualifiers.append(f"license:{slug}")
        qualifier_text = " ".join(qualifiers)
        focused = f"{base} in:name,description {qualifier_text}"
        broad_terms = " ".join(terms[:3])
        broad = f"{broad_terms} in:name,description,readme {qualifier_text}"
        return [focused] if focused == broad else [focused, broad]

    @staticmethod
    def _is_catalogue(repo: dict[str, Any]) -> bool:
        name = str(repo.get("name") or "").lower()
        description = str(repo.get("description") or "").lower()
        return name.startswith("awesome-") or any(
            phrase in description
            for phrase in ("curated list of", "awesome list of", "directory of")
        )

    def search(self, query: str, language: str | None, license_name: str | None,
               max_results: int, include_archived: bool,
               queries: list[str] | None = None) -> list[dict[str, Any]]:
        repositories: dict[str, dict[str, Any]] = {}
        for search_query in queries or self.build_queries(query, language, license_name):
            if include_archived:
                search_query = search_query.replace(" archived:false", "")
            data = self._get(
                "/search/repositories",
                {"q": search_query, "per_page": max_results},
            )
            if not isinstance(data, dict):
                raise GitHubProviderError("GitHub API search response was not an object.")
            items = data.get("items")
            if not isinstance(items, list):
                raise GitHubProviderError("GitHub API search response did not contain repositories.")
            for item in items:
                if (
                    isinstance(item, dict)
                    and isinstance(item.get("full_name"), str)
                    and not self._is_catalogue(item)
                ):
                    repositories.setdefault(item["full_name"], item)
            if len(repositories) >= max_results:
                break
        return list(repositories.values())[:max_results]

    def _readme(self, full_name: str) -> tuple[str | None, str | None]:
        path = "/repos/" + quote(full_name, safe="/") + "/readme"
        try:
            data = self._get(path)
        except GitHubProviderError as exc:
            if exc.status_code == 404:
                return None, None
            raise
        if not isinstance(data, dict):
            raise GitHubProviderError("GitHub API README response was not an object.")
        content = data.get("content")
        if not isinstance(content, str):
            return None, None
        try:
            decoded = base64.b64decode(content).decode("utf-8", errors="replace")
        except (ValueError, binascii.Error):
            return None, None
        html_url = data.get("html_url")
        return decoded[:40_000], html_url if isinstance(html_url, str) else None

    def _issues(self, full_name: str) -> dict[str, int] | None:
        path = "/repos/" + quote(full_name, safe="/") + "/issues"
        try:
            data = self._get(
                path,
                {"state": "all", "sort": "updated", "direction": "desc", "per_page": 100},
            )
        except GitHubProviderError as exc:
            if exc.status_code == 404:
                return None
            raise
        if not isinstance(data, list):
            raise GitHubProviderError("GitHub API issue response was not a list.")
        issues = [
            item for item in data
            if isinstance(item, dict) and "pull_request" not in item
        ]
        if not issues:
            return None
        closed = sum(item.get("state") == "closed" for item in issues)
        return {"sample_size": len(issues), "closed": closed}

    def enrich(self, repositories: list[dict[str, Any]]) -> list[dict[str, Any]]:
        def load(repo: dict[str, Any]) -> dict[str, Any]:
            full_name = repo.get("full_name")
            if not isinstance(full_name, str) or not full_name:
                return {**repo, "readme": None, "issue_sample": None}
            readme, readme_url = self._readme(full_name)
            issue_sample = self._issues(full_name)
            return {
                **repo,
                "readme": readme,
                "readme_url": readme_url,
                "issue_sample": issue_sample,
            }

        enriched: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=min(5, max(1, len(repositories)))) as pool:
            futures = {pool.submit(load, repo): repo for repo in repositories}
            for future in as_completed(futures):
                enriched.append(future.result())
        by_name = {repo.get("full_name"): repo for repo in enriched}
        return [by_name.get(repo.get("full_name"), repo) for repo in repositories]


def parse_github_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC)
