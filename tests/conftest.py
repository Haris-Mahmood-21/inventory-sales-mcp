"""Shared pytest fixtures for temporary SQLite inventory databases."""

from __future__ import annotations

from pathlib import Path

import pytest

from inventory_sales_mcp.db import init_schema, open_read_write_connection


@pytest.fixture
def missing_db_path(tmp_path: Path) -> Path:
    """Path to a SQLite database file that does not exist."""
    return tmp_path / "does_not_exist.db"


@pytest.fixture
def empty_db(tmp_path: Path) -> Path:
    """Initialized SQLite database with empty products and sales tables."""
    db_path = tmp_path / "empty.db"
    with open_read_write_connection(db_path) as conn:
        init_schema(conn)
    return db_path


@pytest.fixture
def well_stocked_db(tmp_path: Path) -> Path:
    """SQLite database where every product is strictly above reorder_level."""
    db_path = tmp_path / "well_stocked.db"
    with open_read_write_connection(db_path) as conn:
        init_schema(conn)
        conn.executemany(
            """
            INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                ("COF-001", "House Espresso Blend", 150000, 20, 5),
                ("MUG-001", "Ceramic Mug", 85000, 12, 4),
            ],
        )
    return db_path


@pytest.fixture
def sample_db(tmp_path: Path) -> Path:
    """Representative test database covering stock states, zero sales, and LIKE literals."""
    db_path = tmp_path / "sample.db"
    products = [
        ("COF-001", "House Espresso Blend", 180000, 20, 5),
        ("MUG-001", "Ceramic Mug", 85000, 15, 5),
        ("TEA-001", "Kashmiri Pink Tea", 95000, 3, 5),
        ("GRN-001", "Hand Coffee Grinder", 650000, 0, 4),
        ("KTL-001", "Gooseneck Kettle", 720000, 1, 6),
        ("FLT-001", "Paper Filters 100pk", 45000, 15, 5),
        ("SPC-001", "100% Arabica_Roast", 210000, 8, 3),
    ]
    sales = [
        # COF-001 historical price (1600.00 PKR) differs from current price (1800.00 PKR).
        ("COF-001", 2, 160000, "2026-10-10"),
        ("COF-001", 3, 180000, "2026-11-05"),
        ("MUG-001", 4, 85000, "2026-11-20"),
        ("TEA-001", 5, 95000, "2026-12-01"),
        ("GRN-001", 1, 650000, "2026-12-15"),
    ]
    with open_read_write_connection(db_path) as conn:
        init_schema(conn)
        conn.executemany(
            """
            INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level)
            VALUES (?, ?, ?, ?, ?)
            """,
            products,
        )
        sku_to_id = {
            row["sku"]: int(row["id"])
            for row in conn.execute("SELECT id, sku FROM products").fetchall()
        }
        conn.executemany(
            """
            INSERT INTO sales (product_id, quantity, unit_price_minor, sale_date)
            VALUES (?, ?, ?, ?)
            """,
            [
                (sku_to_id[sku], qty, unit_price_minor, sale_date)
                for sku, qty, unit_price_minor, sale_date in sales
            ],
        )
    return db_path
