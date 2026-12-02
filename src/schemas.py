from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class RouteDecision(BaseModel):
    intent: Literal["ANALYTICS_SQL", "DATA_QUALITY_AUDIT", "BOTH"] = Field(
        ..., description="Whether the user wants a SQL analytics query, a data quality audit, or both."
    )
    target_tables: List[str] = Field(
        default_factory=list, description="Relevant warehouse tables mentioned or implied."
    )
    reasoning: str = Field(..., description="Brief explanation of routing decision.")


class GeneratedSQL(BaseModel):
    sql_query: str = Field(..., description="Valid, read-only SQLite SELECT query.")
    explanation: str = Field(..., description="Plain-English explanation of what the query computes.")


class DataQualityFinding(BaseModel):
    table_name: str
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    issue_summary: str
    recommended_fix: str


class QualityAuditReport(BaseModel):
    overall_health: Literal["HEALTHY", "WARNING", "CRITICAL"]
    findings: List[DataQualityFinding] = Field(default_factory=list)
    executive_summary: str


class MultiAgentResponse(BaseModel):
    question: str
    intent: str
    sql_query: Optional[str] = None
    sql_explanation: Optional[str] = None
    query_rows: List[dict] = Field(default_factory=list)
    repair_attempts: int = 0
    quality_report: Optional[QualityAuditReport] = None
    agent_trace: List[str] = Field(default_factory=list)
    latency_seconds: float = 0.0
