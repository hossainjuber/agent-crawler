from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.models import ReportSummary, ResearchReport


class ReportStoreError(RuntimeError):
    """A research report could not be persisted or read."""


class ReportStore:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = str(path or os.getenv("AGENT_CRAWLER_DB", "data/agent_crawler.sqlite3"))

    def _connect(self) -> sqlite3.Connection:
        if self.path != ":memory:" and not self.path.startswith("file:"):
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(self.path, timeout=10, uri=self.path.startswith("file:"))
            connection.row_factory = sqlite3.Row
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS reports (
                    run_id TEXT PRIMARY KEY,
                    query TEXT NOT NULL,
                    generated_at TEXT NOT NULL,
                    rubric_version TEXT NOT NULL,
                    top_candidate TEXT,
                    candidate_count INTEGER NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            return connection
        except sqlite3.Error as exc:
            if connection is not None:
                connection.close()
            raise ReportStoreError(f"Unable to open the local report database: {exc}") from exc

    def save(self, report: ResearchReport) -> None:
        payload = report.model_dump(mode="json")
        top_candidate = report.candidates[0].name if report.candidates else None
        try:
            with closing(self._connect()) as connection, connection:
                connection.execute(
                    """
                    INSERT INTO reports
                        (run_id, query, generated_at, rubric_version, top_candidate, candidate_count, payload)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report.run_id,
                        report.query,
                        report.generated_at.isoformat(),
                        report.rubric_version,
                        top_candidate,
                        len(report.candidates),
                        json.dumps(payload, separators=(",", ":")),
                    ),
                )
        except sqlite3.Error as exc:
            raise ReportStoreError(f"Unable to save research report: {exc}") from exc

    def get(self, run_id: str) -> ResearchReport | None:
        try:
            with closing(self._connect()) as connection:
                row = connection.execute(
                    "SELECT payload FROM reports WHERE run_id = ?", (run_id,)
                ).fetchone()
        except sqlite3.Error as exc:
            raise ReportStoreError(f"Unable to read research report: {exc}") from exc
        if row is None:
            return None
        try:
            return ResearchReport.model_validate_json(row["payload"])
        except ValidationError as exc:
            raise ReportStoreError("Stored research report could not be decoded.") from exc

    def list_recent(self, limit: int = 20) -> list[ReportSummary]:
        try:
            with closing(self._connect()) as connection:
                rows = connection.execute(
                    """
                    SELECT run_id, query, generated_at, rubric_version, top_candidate, candidate_count
                    FROM reports
                    ORDER BY generated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise ReportStoreError(f"Unable to list research reports: {exc}") from exc
        return [
            ReportSummary(
                run_id=row["run_id"],
                query=row["query"],
                generated_at=row["generated_at"],
                rubric_version=row["rubric_version"],
                candidate_count=row["candidate_count"],
                top_candidate=row["top_candidate"],
            )
            for row in rows
        ]
