from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.github import GitHubProviderError
from app.models import ResearchReport, ResearchRequest
from app.pipeline import build_research_graph
from app.scoring import RUBRIC_VERSION
from app.store import ReportStore, ReportStoreError


WEB_DIR = Path(__file__).parent / "web"


def create_app(graph: Any | None = None, store: ReportStore | None = None) -> FastAPI:
    app = FastAPI(
        title="Agent Crawler",
        description="Discover AI-agent projects and compare them using cited evidence.",
        version="0.1.0",
    )
    research_graph = graph or build_research_graph()
    report_store = store or ReportStore()

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/research", response_model=ResearchReport)
    def research(request: ResearchRequest) -> ResearchReport:
        try:
            result = research_graph.invoke({"request": request.model_dump(mode="json")})
        except GitHubProviderError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        report = ResearchReport.model_validate(result["report"])
        try:
            report_store.save(report)
        except ReportStoreError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return report

    @app.get("/api/reports")
    def recent_reports(limit: int = 20) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise HTTPException(status_code=422, detail="Limit must be between 1 and 100.")
        try:
            return [report.model_dump(mode="json") for report in report_store.list_recent(limit)]
        except ReportStoreError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/api/reports/{run_id}", response_model=ResearchReport)
    def get_report(run_id: str) -> ResearchReport:
        try:
            report = report_store.get(run_id)
        except ReportStoreError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if report is None:
            raise HTTPException(status_code=404, detail="Research report not found.")
        return report

    @app.get("/api/rubric")
    def rubric() -> dict[str, Any]:
        return {
            "version": RUBRIC_VERSION,
            "criteria": [
                {"key": "capability", "label": "Capability & autonomy", "default_weight": 35},
                {"key": "maturity", "label": "Maturity & reliability", "default_weight": 25},
                {"key": "developer_experience", "label": "Developer experience", "default_weight": 20},
                {"key": "cost_and_licensing", "label": "Cost & licensing", "default_weight": 20},
            ],
        }

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


app = create_app()
