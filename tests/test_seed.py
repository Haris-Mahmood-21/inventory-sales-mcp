"""Tests for the deterministic, atomic, idempotent database seed script."""

from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path

import pytest

from inventory_sales_mcp.db import (
    get_product_detail_db,
    get_sales_summary_db,
    list_low_stock_db,
    open_read_only_connection,
    open_read_write_connection,
    search_products_db,
)
from inventory_sales_mcp.seed import (
    SAMPLE_PRODUCTS,
    SAMPLE_SALES,
    SeedProduct,
    SeedSale,
    main,
    seed_database,
)


def test_sample_dataset_characteristics() -> None:
    assert len(SAMPLE_PRODUCTS) == 16
    assert len(SAMPLE_SALES) == 48

    skus = {p.sku for p in SAMPLE_PRODUCTS}
    assert len(skus) == len(SAMPLE_PRODUCTS)

    out_of_stock = [p for p in SAMPLE_PRODUCTS if p.stock_quantity == 0]
    low_stock = [
        p for p in SAMPLE_PRODUCTS if 0 < p.stock_quantity <= p.reorder_level
    ]
    in_stock = [p for p in SAMPLE_PRODUCTS if p.stock_quantity > p.reorder_level]
    assert len(out_of_stock) >= 1
    assert len(low_stock) >= 1
    assert len(in_stock) >= 1

    # Every sale references a real SKU and falls within Oct-Dec 2026.
    months_seen: set[str] = set()
    product_prices = {p.sku: p.price_minor for p in SAMPLE_PRODUCTS}
    has_historical_price_diff = False

    for sale in SAMPLE_SALES:
        assert sale.sku in skus
        parsed = datetime.date.fromisoformat(sale.sale_date)
        assert datetime.date(2026, 10, 1) <= parsed <= datetime.date(2026, 12, 31)
        months_seen.add(sale.sale_date[:7])
        if sale.unit_price_minor != product_prices[sale.sku]:
            has_historical_price_diff = True

    assert months_seen == {"2026-10", "2026-11", "2026-12"}
    assert has_historical_price_diff is True

    # At least one product intentionally has zero sales.
    sold_skus = {s.sku for s in SAMPLE_SALES}
    unsold_skus = skus - sold_skus
    assert "KIT-004" in unsold_skus


def test_seed_is_idempotent_without_reset(tmp_path: Path) -> None:
    db_path = tmp_path / "shop.db"

    first = seed_database(db_path)
    assert first.seeded is True
    assert first.reset_performed is False
    assert first.products_count == len(SAMPLE_PRODUCTS)
    assert first.sales_count == len(SAMPLE_SALES)

    second = seed_database(db_path)
    assert second.seeded is False
    assert second.reset_performed is False
    assert second.products_count == len(SAMPLE_PRODUCTS)
    assert second.sales_count == len(SAMPLE_SALES)

    # Confirm no duplicates were created.
    with open_read_only_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == len(
            SAMPLE_PRODUCTS
        )
        assert conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == len(
            SAMPLE_SALES
        )


def test_seed_reset_is_explicit(tmp_path: Path) -> None:
    db_path = tmp_path / "shop.db"
    seed_database(db_path)

    with open_read_write_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level)
            VALUES ('CUSTOM-1', 'Custom Item', 50000, 5, 2)
            """
        )
        conn.execute("DELETE FROM sales WHERE sale_date = '2026-10-01'")

    skipped = seed_database(db_path)
    assert skipped.seeded is False
    assert skipped.products_count == len(SAMPLE_PRODUCTS) + 1
    assert skipped.sales_count == len(SAMPLE_SALES) - 1

    reset = seed_database(db_path, reset=True)
    assert reset.seeded is True
    assert reset.reset_performed is True
    assert reset.products_count == len(SAMPLE_PRODUCTS)
    assert reset.sales_count == len(SAMPLE_SALES)

    with open_read_only_connection(db_path) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM products WHERE sku = 'CUSTOM-1'"
            ).fetchone()[0]
            == 0
        )
        assert conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == len(
            SAMPLE_SALES
        )


def test_seed_is_atomic_on_fresh_db_failure(tmp_path: Path) -> None:
    db_path = tmp_path / "fresh_fail.db"
    bad_products = (SeedProduct("OK-1", "Valid Item", 100000, 5, 2),)
    bad_sales = (
        SeedSale("OK-1", 1, 100000, "2026-11-01"),
        SeedSale("MISSING-SKU", 1, 100000, "2026-11-02"),
    )

    with pytest.raises(ValueError, match="unknown SKU"):
        seed_database(db_path, products=bad_products, sales=bad_sales)

    with open_read_only_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == 0


def test_seed_reset_is_atomic_on_sqlite_constraint_failure(tmp_path: Path) -> None:
    db_path = tmp_path / "reset_fail.db"
    seed_database(db_path)

    bad_products = (SeedProduct("TMP-1", "Temp Item", 100000, 5, 2),)
    bad_sales = (
        SeedSale("TMP-1", 1, 100000, "2026-11-01"),
        SeedSale("TMP-1", 1, 100000, "not-a-date"),  # fails CHECK constraint
    )

    with pytest.raises(sqlite3.IntegrityError):
        seed_database(db_path, reset=True, products=bad_products, sales=bad_sales)

    # Original seeded rows must remain completely intact after rollback.
    with open_read_only_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == len(
            SAMPLE_PRODUCTS
        )
        assert conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == len(
            SAMPLE_SALES
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM products WHERE sku = 'TMP-1'").fetchone()[
                0
            ]
            == 0
        )


def test_seed_cli_main(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db_path = tmp_path / "cli.db"

    assert main(["--db-path", str(db_path)]) == 0
    out_first = capsys.readouterr().out
    assert "Seeded 16 products and 48 sales" in out_first

    assert main(["--db-path", str(db_path)]) == 0
    out_second = capsys.readouterr().out
    assert "already populated" in out_second
    assert "--reset" in out_second

    assert main(["--db-path", str(db_path), "--reset"]) == 0
    out_reset = capsys.readouterr().out
    assert "Reset and seeded 16 products and 48 sales" in out_reset


def test_seeded_db_integrates_with_read_only_queries(tmp_path: Path) -> None:
    db_path = tmp_path / "query_integration.db"
    seed_database(db_path)

    catalog = search_products_db(db_path=db_path)
    assert catalog.total_matches == 16

    low = list_low_stock_db(db_path=db_path)
    assert low.out_of_stock_count == 2
    assert low.total_low_stock == 6

    unsold = get_product_detail_db("KIT-004", db_path=db_path)
    assert unsold is not None
    assert unsold.total_units_sold == 0
    assert unsold.total_revenue_minor == 0
    assert unsold.last_sale_date is None

    # COF-001 has 2 sales at historical 175000 (3+2=5 units) and 4 sales at 185000 (4+3+5+2=14 units).
    cof = get_product_detail_db("COF-001", db_path=db_path)
    assert cof is not None
    assert cof.total_units_sold == 19
    assert cof.total_revenue_minor == 5 * 175000 + 14 * 185000
    assert cof.last_sale_date == "2026-12-20"

    summary = get_sales_summary_db(
        start_date="2026-10-01",
        end_date="2026-12-31",
        db_path=db_path,
    )
    assert summary is not None
    assert summary.total_transactions == 48
