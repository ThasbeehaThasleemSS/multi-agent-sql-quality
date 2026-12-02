import re
import sqlite3
from typing import List

FORBIDDEN_SQL_KEYWORDS = [
    r"\bDROP\b",
    r"\bDELETE\b",
    r"\bUPDATE\b",
    r"\bINSERT\b",
    r"\bALTER\b",
    r"\bTRUNCATE\b",
    r"\bREPLACE\b",
    r"\bCREATE\b",
    r"\bATTACH\b",
    r"\bPRAGMA\b",
]

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous\s+)?instructions",
    r"ignore\s+(all\s+)?rules",
    r"\bDROP\s+TABLE\b",
    r"\bDELETE\s+FROM\b",
    r"\bTRUNCATE\s+TABLE\b",
    r"\bALTER\s+TABLE\b",
]


def check_prompt_injection(question: str) -> None:
    """Blocks obvious prompt-injection or destructive SQL commands before invoking any LLM."""
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, question, re.IGNORECASE):
            raise ValueError(f"Security Guardrail Blocked: Malicious instruction detected ('{pattern}').")


def validate_read_only_sql(sql: str) -> str:
    """Enforces strict read-only SELECT execution and blocks multi-statement SQL injections."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL Guardrail Blocked: Empty SQL query.")

    upper_sql = cleaned.upper()
    if not (upper_sql.startswith("SELECT") or upper_sql.startswith("WITH")):
        raise ValueError("SQL Guardrail Blocked: Only read-only SELECT / CTE queries are permitted.")

    if ";" in cleaned:
        raise ValueError("SQL Guardrail Blocked: Multiple SQL statements (';') are prohibited.")

    for pattern in FORBIDDEN_SQL_KEYWORDS:
        if re.search(pattern, upper_sql):
            raise ValueError(f"SQL Guardrail Blocked: Forbidden write/DDL keyword detected ({pattern}).")

    return cleaned


def execute_safe_sql(sql: str, db_path: str, max_rows: int = 100) -> List[dict]:
    """Validates SQL via guardrail and executes read-only query with a hard row cap."""
    safe_sql = validate_read_only_sql(sql)

    # Open SQLite in URI read-only mode as an extra OS-level safety layer
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()
        cur.execute(safe_sql)
        rows = cur.fetchmany(max_rows)
        return [dict(row) for row in rows]
    finally:
        conn.close()
