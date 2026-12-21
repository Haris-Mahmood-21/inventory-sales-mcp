"""Tests for SQLite schema, read-only connections, LIKE escaping, and queries."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from inventory_sales_mcp.db import (
    escape_like_pattern,
    get_product_by_sku_db,
    get_product_detail_db,
    get_sales_summary_db,
    init_schema,
    list_low_stock_db,
    open_read_only_connection,
    open_read_write_connection,
    search_products_db,
)
from inventory_sales_mcp.errors import DatabaseNotFoundError, DatabaseQueryError


def test_schema_constraints_enforced(empty_db: Path) -> None:
    with open_read_write_connection(empty_db) as conn:
        conn.execute(
            """
            INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level)
            VALUES ('COF-001', 'Espresso', 150000, 10, 5)
            """
        )
        product_id = int(
            conn.execute("SELECT id FROM products WHERE sku = 'COF-001'").fetchone()["id"]
        )

        # Case-insensitive duplicate SKU
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level)
                VALUES ('cof-001', 'Duplicate', 100000, 5, 2)
                """
            )

        # Blank SKU / name / negative values
        invalid_products = [
            ("   ", "Valid Name", 1000, 1, 1),
            ("SKU-2", "   ", 1000, 1, 1),
            ("SKU-3", "Bad Price", -1, 1, 1),
            ("SKU-4", "Bad Stock", 1000, -1, 1),
            ("SKU-5", "Bad Reorder", 1000, 1, -1),
        ]
        for row in invalid_products:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    row,
                )

        # Invalid sales rows
        invalid_sales = [
            (99999, 1, 1000, "2026-11-01"),  # unknown FK
            (product_id, 0, 1000, "2026-11-01"),  # zero quantity
            (product_id, -2, 1000, "2026-11-01"),  # negative quantity
            (product_id, 1, -50, "2026-11-01"),  # negative price
            (product_id, 1, 1000, "2026/11/01"),  # invalid date format
        ]
        for row in invalid_sales:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO sales (product_id, quantity, unit_price_minor, sale_date)
                    VALUES (?, ?, ?, ?)
                    """,
                    row,
                )

        # ON DELETE RESTRICT prevents deleting a product that has sales.
        conn.execute(
            """
            INSERT INTO sales (product_id, quantity, unit_price_minor, sale_date)
            VALUES (?, 2, 150000, '2026-11-01')
            """,
            (product_id,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM products WHERE id = ?", (product_id,))


def test_missing_db_raises_without_creating_file(missing_db_path: Path) -> None:
    assert not missing_db_path.exists()

    with pytest.raises(DatabaseNotFoundError):
        with open_read_only_connection(missing_db_path):
            pass
    assert not missing_db_path.exists()

    with pytest.raises(DatabaseNotFoundError):
        search_products_db(db_path=missing_db_path)
    with pytest.raises(DatabaseNotFoundError):
        get_product_by_sku_db("COF-001", db_path=missing_db_path)
    with pytest.raises(DatabaseNotFoundError):
        get_product_detail_db("COF-001", db_path=missing_db_path)
    with pytest.raises(DatabaseNotFoundError):
        list_low_stock_db(db_path=missing_db_path)
    with pytest.raises(DatabaseNotFoundError):
        get_sales_summary_db(db_path=missing_db_path)

    assert not missing_db_path.exists()


def test_read_only_connection_blocks_writes(sample_db: Path) -> None:
    write_statements = [
        "INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level) "
        "VALUES ('NEW-1', 'Unauthorized', 1000, 1, 1)",
        "UPDATE products SET stock_quantity = 999 WHERE sku = 'COF-001'",
        "DELETE FROM products WHERE sku = 'FLT-001'",
        "CREATE TABLE should_not_exist (id INTEGER)",
    ]
    with open_read_only_connection(sample_db) as conn:
        for sql in write_statements:
            with pytest.raises(sqlite3.OperationalError):
                conn.execute(sql)


def test_connections_are_closed_after_use(sample_db: Path, tmp_path: Path) -> None:
    with open_read_only_connection(sample_db) as ro_conn:
        assert ro_conn.execute("SELECT 1").fetchone()[0] == 1
    with pytest.raises(sqlite3.ProgrammingError):
        ro_conn.execute("SELECT 1")

    rw_path = tmp_path / "rw_test.db"
    with open_read_write_connection(rw_path) as rw_conn:
        init_schema(rw_conn)
    with pytest.raises(sqlite3.ProgrammingError):
        rw_conn.execute("SELECT 1")


def test_readonly_uri_handles_special_chars_in_path(tmp_path: Path) -> None:
    special_dir = tmp_path / "shop #1 data"
    db_path = special_dir / "inventory store.db"
    with open_read_write_connection(db_path) as conn:
        init_schema(conn)
        conn.execute(
            """
            INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level)
            VALUES ('COF-001', 'Special Path Coffee', 120000, 5, 2)
            """
        )
    product = get_product_by_sku_db("COF-001", db_path=db_path)
    assert product is not None
    assert product.name == "Special Path Coffee"


def test_uninitialized_db_raises_database_query_error(tmp_path: Path) -> None:
    blank_file = tmp_path / "blank.db"
    blank_file.write_bytes(b"")

    with pytest.raises(DatabaseQueryError):
        search_products_db(db_path=blank_file)
    with pytest.raises(DatabaseQueryError):
        get_product_by_sku_db("COF-001", db_path=blank_file)
    with pytest.raises(DatabaseQueryError):
        get_product_detail_db("COF-001", db_path=blank_file)
    with pytest.raises(DatabaseQueryError):
        list_low_stock_db(db_path=blank_file)
    with pytest.raises(DatabaseQueryError):
        get_sales_summary_db(db_path=blank_file)


def test_escape_like_pattern_and_literal_matching(sample_db: Path) -> None:
    assert escape_like_pattern(r"100%_a\b") == r"100\%\_a\\b"

    pct_result = search_products_db(query="100%", db_path=sample_db)
    assert [row.sku for row in pct_result.rows] == ["SPC-001"]

    underscore_result = search_products_db(query="_", db_path=sample_db)
    assert [row.sku for row in underscore_result.rows] == ["SPC-001"]

    backslash_result = search_products_db(query="\\", db_path=sample_db)
    assert backslash_result.rows == ()
    assert backslash_result.total_matches == 0


@pytest.mark.parametrize(
    "payload",
    [
        "' OR '1'='1",
        "%' OR 1=1 --",
        "COF-001'; DROP TABLE products; --",
    ],
)
def test_parameterized_sql_blocks_injection(sample_db: Path, payload: str) -> None:
    result = search_products_db(query=payload, db_path=sample_db)
    assert result.rows == ()
    assert result.total_matches == 0
    assert get_product_by_sku_db(payload, db_path=sample_db) is None
    # Verify products table is completely intact afterwards.
    all_products = search_products_db(db_path=sample_db)
    assert all_products.total_matches == 7


def test_search_products_db(sample_db: Path, empty_db: Path) -> None:
    all_res = search_products_db(db_path=sample_db)
    assert all_res.total_matches == 7
    assert [r.sku for r in all_res.rows] == sorted(r.sku for r in all_res.rows)

    limited = search_products_db(limit=2, db_path=sample_db)
    assert limited.total_matches == 7
    assert len(limited.rows) == 2

    by_name = search_products_db(query="espresso", db_path=sample_db)
    assert [r.sku for r in by_name.rows] == ["COF-001"]

    by_sku = search_products_db(query="tea-00", db_path=sample_db)
    assert [r.sku for r in by_sku.rows] == ["TEA-001"]

    in_stock = search_products_db(in_stock_only=True, db_path=sample_db)
    assert in_stock.total_matches == 6
    assert "GRN-001" not in {r.sku for r in in_stock.rows}

    empty_res = search_products_db(db_path=empty_db)
    assert empty_res.total_matches == 0
    assert empty_res.rows == ()


def test_get_product_and_detail_db(sample_db: Path) -> None:
    basic = get_product_by_sku_db("cof-001", db_path=sample_db)
    assert basic is not None
    assert basic.sku == "COF-001"
    assert basic.price_minor == 180000

    assert get_product_by_sku_db("MISSING-99", db_path=sample_db) is None
    assert get_product_detail_db("MISSING-99", db_path=sample_db) is None

    # Historical unit_price_minor must be used: 2*160000 + 3*180000 = 860000
    detail = get_product_detail_db("cof-001", db_path=sample_db)
    assert detail is not None
    assert detail.total_units_sold == 5
    assert detail.total_revenue_minor == 860000
    assert detail.last_sale_date == "2026-11-05"

    # Zero-sale product
    zero_sale = get_product_detail_db("FLT-001", db_path=sample_db)
    assert zero_sale is not None
    assert zero_sale.total_units_sold == 0
    assert zero_sale.total_revenue_minor == 0
    assert zero_sale.last_sale_date is None


def test_list_low_stock_db(sample_db: Path, well_stocked_db: Path) -> None:
    low = list_low_stock_db(db_path=sample_db)
    assert low.total_low_stock == 3
    assert low.out_of_stock_count == 1
    # Out-of-stock first (GRN-001), then largest deficit (KTL-001: 5 > TEA-001: 2).
    assert [r.sku for r in low.rows] == ["GRN-001", "KTL-001", "TEA-001"]

    limited = list_low_stock_db(limit=2, db_path=sample_db)
    assert limited.total_low_stock == 3
    assert limited.out_of_stock_count == 1
    assert [r.sku for r in limited.rows] == ["GRN-001", "KTL-001"]

    exclude_oos = list_low_stock_db(include_out_of_stock=False, db_path=sample_db)
    assert exclude_oos.total_low_stock == 2
    assert exclude_oos.out_of_stock_count == 0
    assert [r.sku for r in exclude_oos.rows] == ["KTL-001", "TEA-001"]

    stocked = list_low_stock_db(db_path=well_stocked_db)
    assert stocked.total_low_stock == 0
    assert stocked.out_of_stock_count == 0
    assert stocked.rows == ()


def test_get_sales_summary_db(sample_db: Path, empty_db: Path) -> None:
    overall = get_sales_summary_db(db_path=sample_db)
    assert overall is not None
    assert overall.resolved_sku is None
    assert overall.total_transactions == 5
    assert overall.total_units_sold == 15
    # 2*160000 + 3*180000 + 4*85000 + 5*95000 + 1*650000 = 2325000
    assert overall.total_revenue_minor == 2325000
    assert [r.sku for r in overall.top_products] == [
        "COF-001",
        "GRN-001",
        "TEA-001",
        "MUG-001",
    ]

    top_two = get_sales_summary_db(top_n=2, db_path=sample_db)
    assert top_two is not None
    assert [r.sku for r in top_two.top_products] == ["COF-001", "GRN-001"]

    # Inclusive date range (Nov only)
    nov = get_sales_summary_db(
        start_date="2026-11-05",
        end_date="2026-11-20",
        db_path=sample_db,
    )
    assert nov is not None
    assert nov.total_transactions == 2
    assert nov.total_units_sold == 7
    assert nov.total_revenue_minor == 880000

    # SKU filter (case-insensitive)
    cof = get_sales_summary_db(sku="cof-001", db_path=sample_db)
    assert cof is not None
    assert cof.resolved_sku == "COF-001"
    assert cof.total_transactions == 2
    assert cof.total_revenue_minor == 860000

    # Valid SKU with zero sales
    zero_sku = get_sales_summary_db(sku="FLT-001", db_path=sample_db)
    assert zero_sku is not None
    assert zero_sku.resolved_sku == "FLT-001"
    assert zero_sku.total_transactions == 0
    assert zero_sku.total_units_sold == 0
    assert zero_sku.total_revenue_minor == 0
    assert zero_sku.top_products == ()

    # Nonexistent SKU returns None
    assert get_sales_summary_db(sku="NO-SUCH", db_path=sample_db) is None

    # Out-of-range dates return zeroed metrics
    none_in_period = get_sales_summary_db(
        start_date="2025-01-01",
        end_date="2025-12-31",
        db_path=sample_db,
    )
    assert none_in_period is not None
    assert none_in_period.total_transactions == 0
    assert none_in_period.total_revenue_minor == 0

    # Empty DB returns zeroed metrics
    empty_summary = get_sales_summary_db(db_path=empty_db)
    assert empty_summary is not None
    assert empty_summary.total_transactions == 0
    assert empty_summary.top_products == ()
