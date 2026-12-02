import os
import sqlite3
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

WAREHOUSE_DB_PATH = os.getenv("WAREHOUSE_DB_PATH", "data/enterprise_warehouse.db")


def init_warehouse(db_path: str = WAREHOUSE_DB_PATH) -> None:
    """Creates a realistic 3-table Gold SQL warehouse with planted ETL anomalies for auditing."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    if os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE customers (
            customer_id TEXT PRIMARY KEY,
            customer_name TEXT NOT NULL,
            region TEXT,
            tier TEXT NOT NULL,
            signup_date TEXT NOT NULL
        );

        CREATE TABLE products (
            product_id TEXT PRIMARY KEY,
            product_name TEXT NOT NULL,
            category TEXT NOT NULL,
            unit_price REAL NOT NULL
        );

        CREATE TABLE orders (
            record_id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            product_id TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            total_amount REAL NOT NULL,
            order_date TEXT NOT NULL,
            status TEXT NOT NULL
        );
        """
    )

    # 1. Customers (Includes intentional NULL region anomalies on 2 enterprise rows)
    customers = [
        ("CUST-001", "Zoho Corp India", "South", "Enterprise", "2024-01-15"),
        ("CUST-002", "Tata Digital", "West", "Enterprise", "2024-03-10"),
        ("CUST-003", "Freshworks SaaS", "South", "Growth", "2024-05-22"),
        ("CUST-004", "Infosys BPM", None, "Enterprise", "2024-06-18"),       # Planted NULL anomaly
        ("CUST-005", "Swiggy Instamart", "South", "Enterprise", "2024-07-02"),
        ("CUST-006", "Razorpay Fintech", None, "Growth", "2024-08-19"),       # Planted NULL anomaly
        ("CUST-007", "HDFC Securities", "West", "Enterprise", "2024-09-05"),
        ("CUST-008", "Apollo Health", "South", "Startup", "2024-10-12"),
    ]
    cur.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?);", customers)

    # 2. Products (Includes 1 negative unit_price ETL bug)
    products = [
        ("PROD-101", "Cloud Data Warehouse", "Analytics", 2500.00),
        ("PROD-102", "Streaming Kafka Cluster", "Ingestion", 1800.00),
        ("PROD-103", "AI Vector Search Engine", "AI", 3200.00),
        ("PROD-104", "Automated ETL Connector", "Ingestion", 950.00),
        ("PROD-105", "Legacy Cold Storage", "Storage", -150.00),  # Planted negative price bug
    ]
    cur.executemany("INSERT INTO products VALUES (?, ?, ?, ?);", products)

    # 3. Orders (Includes 1 duplicate order_id and 1 negative total_amount anomaly)
    orders = [
        ("ORD-5001", "CUST-001", "PROD-101", 2, 5000.00, "2026-10-01", "COMPLETED"),
        ("ORD-5002", "CUST-002", "PROD-103", 1, 3200.00, "2026-10-03", "COMPLETED"),
        ("ORD-5003", "CUST-003", "PROD-102", 3, 5400.00, "2026-10-05", "COMPLETED"),
        ("ORD-5004", "CUST-004", "PROD-101", 1, 2500.00, "2026-10-08", "COMPLETED"),
        ("ORD-5004", "CUST-004", "PROD-101", 1, 2500.00, "2026-10-08", "COMPLETED"),  # Planted duplicate order_id
        ("ORD-5005", "CUST-005", "PROD-104", 4, 3800.00, "2026-10-12", "COMPLETED"),
        ("ORD-5006", "CUST-006", "PROD-103", 2, 6400.00, "2026-10-15", "PENDING"),
        ("ORD-5007", "CUST-007", "PROD-102", 2, 3600.00, "2026-10-18", "COMPLETED"),
        ("ORD-5008", "CUST-008", "PROD-105", 1, -150.00, "2026-10-20", "FAILED"),     # Planted negative amount
        ("ORD-5009", "CUST-001", "PROD-103", 2, 6400.00, "2026-11-02", "COMPLETED"),
        ("ORD-5010", "CUST-002", "PROD-101", 3, 7500.00, "2026-11-05", "COMPLETED"),
        ("ORD-5011", "CUST-005", "PROD-101", 1, 2500.00, "2026-11-10", "COMPLETED"),
    ]
    cur.executemany(
        "INSERT INTO orders (order_id, customer_id, product_id, quantity, total_amount, order_date, status) VALUES (?, ?, ?, ?, ?, ?, ?);",
        orders,
    )

    conn.commit()
    conn.close()


def get_schema_metadata(db_path: str = WAREHOUSE_DB_PATH) -> str:
    """Returns DDL table schemas + sample row structure (never dumps huge raw tables)."""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
    tables = cur.fetchall()
    conn.close()
    return "\n\n".join(f"-- Table: {name}\n{ddl};" for name, ddl in tables)


def profile_warehouse_tables(db_path: str = WAREHOUSE_DB_PATH) -> dict:
    """Deterministic Python profiling tool used by the Data Quality Audit Agent."""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    profile = {}

    # Check customers table
    cur.execute("SELECT COUNT(*), SUM(CASE WHEN region IS NULL THEN 1 ELSE 0 END) FROM customers;")
    cust_total, cust_null_region = cur.fetchone()
    profile["customers"] = {
        "row_count": cust_total,
        "null_region_count": cust_null_region or 0,
    }

    # Check products table
    cur.execute("SELECT COUNT(*), SUM(CASE WHEN unit_price < 0 THEN 1 ELSE 0 END) FROM products;")
    prod_total, prod_neg_price = cur.fetchone()
    profile["products"] = {
        "row_count": prod_total,
        "negative_price_count": prod_neg_price or 0,
    }

    # Check orders table
    cur.execute("SELECT COUNT(*), COUNT(DISTINCT order_id), SUM(CASE WHEN total_amount < 0 THEN 1 ELSE 0 END) FROM orders;")
    ord_total, ord_distinct, ord_neg_amt = cur.fetchone()
    profile["orders"] = {
        "row_count": ord_total,
        "distinct_order_ids": ord_distinct,
        "duplicate_order_id_count": ord_total - ord_distinct,
        "negative_total_amount_count": ord_neg_amt or 0,
    }

    conn.close()
    return profile
