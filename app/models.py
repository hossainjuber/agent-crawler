from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RubricWeights(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability: float = Field(default=35, ge=0, le=100)
    maturity: float = Field(default=25, ge=0, le=100)
    developer_experience: float = Field(default=20, ge=0, le=100)
    cost_and_licensing: float = Field(default=20, ge=0, le=100)

    @model_validator(mode="after")
    def require_positive_total(self) -> RubricWeights:
        if sum(self.model_dump().values()) <= 0:
            raise ValueError("At least one rubric weight must be greater than zero.")
        return self


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=3, max_length=500)
    language: str | None = Field(default=None, max_length=40)
    license: str | None = Field(default=None, max_length=40)
    max_results: int = Field(default=8, ge=1, le=10)
    include_archived: bool = False
    weights: RubricWeights = Field(default_factory=RubricWeights)

    @field_validator("query")
    @classmethod
    def trim_query(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("Enter at least 3 non-whitespace characters.")
        return value

    @field_validator("language", "license")
    @classmethod
    def trim_optional_filters(cls, value: str | None) -> str | None:
        return value.strip() if value and value.strip() else None

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: str | None) -> str | None:
        if value and not re.fullmatch(r"[A-Za-z0-9+#.-]+", value):
            raise ValueError("Language filter must be a language name, such as Python or TypeScript.")
        return value


class Evidence(BaseModel):
    claim: str
    excerpt: str
    source_url: str
    source_type: Literal["repository", "readme"]
    observed_at: datetime
    confidence: float = Field(ge=0, le=1)


class CriterionResult(BaseModel):
    key: str
    label: str
    weight: float
    score: float | None
    evidence_coverage: float = Field(ge=0, le=1)
    rationale: str
    evidence: list[Evidence] = Field(default_factory=list)


class CandidateResult(BaseModel):
    name: str
    url: str
    description: str
    language: str | None
    license: str | None
    stars: int
    last_updated: datetime | None
    score: float | None
    confidence: float
    evidence_coverage: float
    criteria: list[CriterionResult]
    limitations: list[str]


class ResearchReport(BaseModel):
    run_id: str
    query: str
    search_queries: list[str]
    generated_at: datetime
    rubric_version: str
    sources_queried: list[str]
    stage_log: list[str]
    candidates: list[CandidateResult]
    limitations: list[str]


class ReportSummary(BaseModel):
    run_id: str
    query: str
    generated_at: datetime
    rubric_version: str
    candidate_count: int
    top_candidate: str | None
