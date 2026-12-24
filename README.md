# Agent Crawler

Agent Crawler discovers public GitHub projects related to AI agents and ranks them using an evidence-backed, configurable rubric. It is a runnable FastAPI application with a browser interface and a LangGraph research pipeline. No LLM key is required: signal extraction and arithmetic are deterministic, and the report links each finding to its source.

## Run locally

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
cp .env.example .env
# Optional: add a public-repository-read GitHub token to .env and export it as GITHUB_TOKEN.
python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080). The API documentation is at `/docs`; use `POST /api/research` for JSON reports. Reports are persisted locally in `data/agent_crawler.sqlite3` (override with `AGENT_CRAWLER_DB`); `GET /api/reports` lists recent runs, and `GET /api/reports/{run_id}` retrieves a saved report. `/health` is a liveness endpoint and `/api/rubric` describes the default rubric.

GitHub permits 60 unauthenticated API requests per hour and 5,000 with a token. Each run uses up to two repository searches and at most one README and one recent-issues request per candidate (up to 22 API requests for 10 candidates). Transient network errors and server errors are retried twice with bounded backoff; rate limits and other provider failures are returned explicitly. The application sends requests only to `api.github.com`.

Example request:

```json
{
  "query": "Python agents for browser automation with human approval",
  "language": "Python",
  "max_results": 8,
  "include_archived": false,
  "weights": {
    "capability": 35,
    "maturity": 25,
    "developer_experience": 20,
    "cost_and_licensing": 20
  }
}
```

## Pipeline and scoring

LangGraph executes five sequential stages: plan the query, discover repositories, retrieve README and recent issue evidence, evaluate signals, and compile a report. GitHub search is currently the discovery source; no broader web search is implied.

The default 0–5 rubric weights are capability and autonomy (35%), maturity and reliability (25%), developer experience (20%), and cost and licensing (20%). Request weights may be changed; their relative proportions are normalized during ranking. Missing evidence is represented as `null`, not silently treated as a zero. The aggregate score is the weighted mean of available criteria, while evidence coverage shows the portion of the rubric represented by scored criteria. Confidence combines evidence quality with coverage. The API includes the per-criterion rationale, excerpts, source URLs, observation dates, and limitations.

Signals are intentionally conservative. Capability signals are documented tools/integrations, planning, persistent memory/state, and human approval controls. Maturity uses repository activity, stars/forks, archive status, and a sample of up to 100 most-recently-updated non-PR issues. The issue metric is a closure fraction, not proof issues were resolved; all repository activity signals are limited proxies. Developer experience looks for setup documentation, SDK/language examples, and deployment guidance. Licensing uses recognized GitHub SPDX metadata; absence of a recognized license is reported as unknown, not as an open-source license. Hosted price details are only reported when found in project text. Community sentiment and token efficiency are not scored; enterprise adoption, legal status, hosted pricing completeness, and safety effectiveness are not independently verified.

## Tests

```bash
pytest
```

Tests use a fake GitHub provider and do not require network access or credentials.
