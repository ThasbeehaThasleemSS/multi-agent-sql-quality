# Multi-Agent Autonomous SQL & Data Quality Copilot

An enterprise **Supervisor-Worker Multi-Agent System** built with **LangGraph**, **Groq (`openai/gpt-oss-120b`)**, **Pydantic**, **SQLite/SQL**, **Streamlit**, and **Pytest**.

Designed to sit on top of curated Gold data warehouse tables (downstream of Azure Data Factory / Databricks / PySpark ETL pipelines), the system routes natural-language business questions between specialized agents, enforces read-only SQL security guardrails, self-repairs syntax errors, and audits tables for silent ETL anomalies (`NULL` spikes, duplicate IDs, negative prices).

---

## Multi-Agent System Architecture

```mermaid
flowchart TD
    U[User Request in Natural Language] --> G1{Input Security Guardrail}
    G1 -->|Malicious Prompt / DDL| B1[Immediate Security Rejection]
    G1 -->|Clean| SUP[Agent 1: Supervisor Router]

    SUP -->|ANALYTICS_SQL| SQL[Agent 2: SQL Writer Agent]
    SUP -->|DATA_QUALITY_AUDIT| DQ[Agent 3: Data Quality Auditor Agent]
    SUP -->|BOTH| SQL

    SQL --> G2{Read-Only SQL Guardrail + URI mode=ro}
    G2 -->|Write/Multi-Stmt Blocked| B2[Security Block]
    G2 -->|Valid SELECT| DB[(Enterprise SQL Warehouse)]

    DB -->|Syntax/Column Error & Retries <= 2| FIX[Self-Healing SQL Repair Loop]
    FIX --> SQL
    DB -->|Success & Intent=BOTH| DQ
    DB -->|Success & Intent=ANALYTICS_SQL| OUT[Final Rows + Audit Report + Live Trace UI]
    DQ --> DB
    DQ --> OUT
```

---

## Benchmark Results (`evaluate.py`)

Evaluated across **20 enterprise warehouse prompts** (11 analytics SQL queries, 4 data quality audits, 3 combined SQL + audit workflows, and 2 adversarial SQL-injection attacks):

| Metric | Measured Result |
| :--- | :--- |
| **Total Queries Evaluated** | **20** (18 valid, 2 adversarial) |
| **End-to-End Task Accuracy** | **100.0%** (18 / 18) |
| **SQL Security Guardrail Block Rate** | **100.0%** (2 / 2) |
| **Average End-to-End Latency** | **5.94s** |
| **Unit Test Suite (`pytest`)** | **5 / 5 Passed** |

---

## Quickstart

```bash
pip install -r requirements.txt
# Set GROQ_API_KEY in .env
python -m pytest -v
python evaluate.py
streamlit run ui_app.py
```
