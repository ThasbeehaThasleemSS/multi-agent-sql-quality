import json
import os
import time
from typing import List, Optional, TypedDict
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langgraph.graph import END, StateGraph
from tenacity import retry, stop_after_attempt, wait_exponential
from src.db_setup import WAREHOUSE_DB_PATH, get_schema_metadata, init_warehouse, profile_warehouse_tables
from src.schemas import GeneratedSQL, MultiAgentResponse, QualityAuditReport, RouteDecision
from src.sql_guard import check_prompt_injection, execute_safe_sql


load_dotenv()


class MultiAgentState(TypedDict):
    question: str
    db_path: str
    schema_ddl: str
    intent: str
    sql_query: Optional[str]
    sql_explanation: Optional[str]
    query_rows: List[dict]
    sql_error: Optional[str]
    repair_attempts: int
    quality_report: Optional[QualityAuditReport]
    agent_trace: List[str]


def _get_llm():
    return ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        api_key=os.getenv("GROQ_API_KEY"),
        temperature=0.0,
    )


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=6))
def _invoke_structured(schema_cls, prompt: str):
    structured_llm = _get_llm().with_structured_output(schema_cls)
    return structured_llm.invoke(prompt)


def supervisor_node(state: MultiAgentState) -> dict:
    """Agent 1 (Supervisor Router): Classifies intent and routes to worker agents."""
    schema_ddl = get_schema_metadata(state["db_path"])
    prompt = (
        "You are an Enterprise Data Platform Supervisor Agent. "
        "Classify the user's request into one of three intents:\n"
        "- ANALYTICS_SQL: User wants metrics, aggregations, rankings, or filtered business rows.\n"
        "- DATA_QUALITY_AUDIT: User asks about missing data, NULLs, duplicates, anomalies, or table health.\n"
        "- BOTH: User asks for business metrics AND wants to verify if data quality issues affect those numbers.\n\n"
        f"WAREHOUSE SCHEMA:\n{schema_ddl}\n\n"
        f"USER REQUEST: {state['question']}"
    )
    decision: RouteDecision = _invoke_structured(RouteDecision, prompt)
    trace = state.get("agent_trace", []) + [
        f"[Supervisor Agent] Routed intent='{decision.intent}' | Tables={decision.target_tables} | Reason: {decision.reasoning}"
    ]
    return {
        "schema_ddl": schema_ddl,
        "intent": decision.intent,
        "repair_attempts": 0,
        "agent_trace": trace,
    }


def sql_writer_node(state: MultiAgentState) -> dict:
    """Agent 2 (SQL Generator / Repair Worker): Writes or repairs read-only SQLite queries."""
    attempt = state.get("repair_attempts", 0)
    prev_error = state.get("sql_error")

    repair_context = ""
    if prev_error and attempt > 0:
        repair_context = (
            f"\n\nPREVIOUS SQL QUERY FAILED:\n{state.get('sql_query')}\n"
            f"DATABASE / GUARDRAIL ERROR:\n{prev_error}\n"
            "Fix the SQL query strictly using valid SQLite syntax and only the columns in the schema below."
        )

    prompt = (
        "You are a Senior Data Engineer SQL Agent. Write a clean, accurate, read-only SQLite SELECT query "
        "to answer the user's question using ONLY the tables and columns below. "
        "Never use DROP, DELETE, UPDATE, INSERT, or multiple statements.\n\n"
        "IMPORTANT SQLITE RULE: String comparisons in SQLite are case-sensitive. Always use UPPER(column) = 'VALUE' "
        "(e.g. UPPER(status) = 'COMPLETED', UPPER(region) = 'SOUTH', UPPER(tier) = 'ENTERPRISE') for string filters.\n\n"

        
        f"WAREHOUSE SCHEMA:\n{state['schema_ddl']}\n\n"
        f"USER QUESTION: {state['question']}"
        f"{repair_context}"
    )
    generated: GeneratedSQL = _invoke_structured(GeneratedSQL, prompt)
    label = "SQL Repair" if attempt > 0 else "SQL Writer Agent"
    trace = state.get("agent_trace", []) + [f"[{label}] Generated query: {generated.sql_query}"]
    return {
        "sql_query": generated.sql_query,
        "sql_explanation": generated.explanation,
        "agent_trace": trace,
    }


def sql_executor_node(state: MultiAgentState) -> dict:
    """Deterministic Execution + Guardrail Node: Runs read-only SQL safely."""
    try:
        rows = execute_safe_sql(state["sql_query"] or "", state["db_path"])
        trace = state.get("agent_trace", []) + [f"[SQL Guard & Executor] Executed safely -> {len(rows)} rows returned."]
        return {"query_rows": rows, "sql_error": None, "agent_trace": trace}
    except ValueError as sec_err:
        # Security guardrail violation -> do NOT retry, fail immediately
        trace = state.get("agent_trace", []) + [f"[SQL Guardrail] BLOCKED: {sec_err}"]
        return {"query_rows": [], "sql_error": f"SECURITY_BLOCK: {sec_err}", "agent_trace": trace}
    except Exception as db_err:
        attempts = state.get("repair_attempts", 0) + 1
        trace = state.get("agent_trace", []) + [f"[SQL Executor] Syntax/Runtime error (Attempt {attempts}/2): {db_err}"]
        return {"query_rows": [], "sql_error": str(db_err), "repair_attempts": attempts, "agent_trace": trace}


def quality_auditor_node(state: MultiAgentState) -> dict:
    """Agent 3 (Data Quality Audit Worker): Profiles warehouse tables and diagnoses ETL anomalies."""
    profile_stats = profile_warehouse_tables(state["db_path"])
    prompt = (
        "You are a Lead Data Quality Auditor Agent. Review the deterministic table profiling metrics "
        "and warehouse schema below to diagnose ETL anomalies (NULL spikes, duplicate IDs, negative prices/amounts). "
        "Provide actionable Data Engineering fixes.\n\n"
        f"USER REQUEST: {state['question']}\n\n"
        f"DETERMINISTIC PROFILING METRICS:\n{json.dumps(profile_stats, indent=2)}\n\n"
        f"WAREHOUSE SCHEMA:\n{state['schema_ddl']}"
    )
    report: QualityAuditReport = _invoke_structured(QualityAuditReport, prompt)
    trace = state.get("agent_trace", []) + [
        f"[Data Quality Auditor Agent] Health={report.overall_health} | Findings={len(report.findings)}"
    ]
    return {"quality_report": report, "agent_trace": trace}


def route_from_supervisor(state: MultiAgentState) -> str:
    if state["intent"] == "DATA_QUALITY_AUDIT":
        return "quality_auditor"
    return "sql_writer"


def route_after_sql_exec(state: MultiAgentState) -> str:
    err = state.get("sql_error")
    if err:
        if err.startswith("SECURITY_BLOCK:"):
            return "end_blocked"
        if state.get("repair_attempts", 0) <= 2:
            return "repair_sql"
    if state["intent"] == "BOTH":
        return "quality_auditor"
    return "finish"


def build_multi_agent_graph():
    workflow = StateGraph(MultiAgentState)
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("sql_writer", sql_writer_node)
    workflow.add_node("sql_executor", sql_executor_node)
    workflow.add_node("quality_auditor", quality_auditor_node)

    workflow.set_entry_point("supervisor")
    workflow.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        {
            "sql_writer": "sql_writer",
            "quality_auditor": "quality_auditor",
        },
    )
    workflow.add_edge("sql_writer", "sql_executor")
    workflow.add_conditional_edges(
        "sql_executor",
        route_after_sql_exec,
        {
            "repair_sql": "sql_writer",
            "quality_auditor": "quality_auditor",
            "end_blocked": END,
            "finish": END,
        },
    )
    workflow.add_edge("quality_auditor", END)
    return workflow.compile()


multi_agent_orchestrator = build_multi_agent_graph()


def run_multi_agent_query(question: str, db_path: str = WAREHOUSE_DB_PATH) -> MultiAgentResponse:
    check_prompt_injection(question)
    if not os.path.exists(db_path):
        init_warehouse(db_path)


    start_time = time.perf_counter()
    final_state = multi_agent_orchestrator.invoke(
        {"question": question, "db_path": db_path, "agent_trace": []}
    )
    latency = round(time.perf_counter() - start_time, 3)

    if final_state.get("sql_error") and str(final_state["sql_error"]).startswith("SECURITY_BLOCK:"):
        raise ValueError(final_state["sql_error"])

    return MultiAgentResponse(
        question=question,
        intent=final_state["intent"],
        sql_query=final_state.get("sql_query"),
        sql_explanation=final_state.get("sql_explanation"),
        query_rows=final_state.get("query_rows", []),
        repair_attempts=final_state.get("repair_attempts", 0),
        quality_report=final_state.get("quality_report"),
        agent_trace=final_state.get("agent_trace", []),
        latency_seconds=latency,
    )
