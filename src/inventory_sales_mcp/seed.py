"""Deterministic, atomic, idempotent CLI seed script for sample retail data."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from inventory_sales_mcp.config import get_db_path
from inventory_sales_mcp.db import init_schema, open_read_write_connection


@dataclass(frozen=True, slots=True)
class SeedProduct:
    """Product record to seed with integer PKR minor-unit pricing."""

    sku: str
    name: str
    price_minor: int
    stock_quantity: int
    reorder_level: int


@dataclass(frozen=True, slots=True)
class SeedSale:
    """Historical sale record linked to a product by SKU."""

    sku: str
    quantity: int
    unit_price_minor: int
    sale_date: str


@dataclass(frozen=True, slots=True)
class SeedResult:
    """Outcome summary returned by seed_database()."""

    db_path: Path
    seeded: bool
    products_count: int
    sales_count: int
    reset_performed: bool


# 16 realistic products for a small specialty coffee & kitchenware shop (prices in PKR paisa).
SAMPLE_PRODUCTS: Final[tuple[SeedProduct, ...]] = (
    # Coffee beans (in-stock, low-stock, out-of-stock)
    SeedProduct("COF-001", "House Espresso Blend 250g", 185000, 24, 8),
    SeedProduct("COF-002", "Single-Origin Arabica Beans 250g", 240000, 3, 6),  # low stock
    SeedProduct("COF-003", "Medium Roast Filter Ground 250g", 165000, 18, 6),
    SeedProduct("COF-004", "Dark Roast Decaf Beans 250g", 215000, 0, 5),  # out of stock
    # Teas
    SeedProduct("TEA-001", "Kashmiri Pink Tea Mix 200g", 115000, 16, 6),
    SeedProduct("TEA-002", "Peshawari Kahwa Loose Leaf 150g", 78050, 2, 5),  # low stock
    SeedProduct("TEA-003", "Masala Chai Spice Tin 200g", 135000, 0, 4),  # out of stock
    # Brewing equipment
    SeedProduct("BRW-001", "Ceramic Pour-Over Dripper V60", 265000, 14, 5),
    SeedProduct("BRW-002", "Stainless French Press 600ml", 420000, 2, 4),  # low stock
    SeedProduct("BRW-003", "Gooseneck Pour-Over Kettle 900ml", 780000, 9, 3),
    SeedProduct("BRW-004", "Burr Hand Coffee Grinder", 950000, 1, 3),  # low stock
    # Drinkware & kitchenware (KIT-004 intentionally has zero sales)
    SeedProduct("KIT-001", "Double-Wall Espresso Glass Set (2pc)", 195000, 22, 6),
    SeedProduct("KIT-002", "Handcrafted Ceramic Coffee Mug 300ml", 110000, 28, 8),
    SeedProduct("KIT-003", "Unbleached Paper Filters (100pk)", 55000, 35, 10),
    SeedProduct("KIT-004", "Bamboo Pour-Over Coffee Server Stand", 380000, 6, 2),  # zero sales
    SeedProduct("KIT-005", "Digital Kitchen & Brew Scale", 480000, 11, 4),
)

# 48 deterministic sales spanning roughly 3 months ending December 2026.
# Historical unit_price_minor differs from current catalog price on COF-001 and BRW-001
# so revenue aggregations can be verified against recorded sale prices.
SAMPLE_SALES: Final[tuple[SeedSale, ...]] = (
    # October 2026 (16 sales)
    SeedSale("COF-001", 3, 175000, "2026-10-01"),  # historical price: PKR 1,750.00
    SeedSale("KIT-002", 4, 110000, "2026-10-03"),
    SeedSale("TEA-001", 2, 115000, "2026-10-04"),
    SeedSale("BRW-001", 1, 240000, "2026-10-06"),  # promotional price: PKR 2,400.00
    SeedSale("KIT-003", 5, 55000, "2026-10-08"),
    SeedSale("COF-002", 2, 240000, "2026-10-10"),
    SeedSale("TEA-002", 3, 78050, "2026-10-12"),
    SeedSale("COF-003", 2, 165000, "2026-10-14"),
    SeedSale("BRW-002", 1, 420000, "2026-10-16"),
    SeedSale("KIT-001", 2, 195000, "2026-10-18"),
    SeedSale("COF-004", 2, 215000, "2026-10-20"),
    SeedSale("TEA-003", 1, 135000, "2026-10-22"),
    SeedSale("BRW-003", 1, 780000, "2026-10-24"),
    SeedSale("COF-001", 2, 175000, "2026-10-27"),  # historical price: PKR 1,750.00
    SeedSale("KIT-005", 1, 480000, "2026-10-29"),
    SeedSale("KIT-002", 3, 110000, "2026-10-31"),
    # November 2026 (16 sales)
    SeedSale("COF-001", 4, 185000, "2026-11-02"),
    SeedSale("BRW-004", 1, 950000, "2026-11-04"),
    SeedSale("TEA-001", 3, 115000, "2026-11-05"),
    SeedSale("KIT-003", 4, 55000, "2026-11-07"),
    SeedSale("COF-002", 3, 240000, "2026-11-09"),
    SeedSale("BRW-001", 2, 265000, "2026-11-11"),
    SeedSale("COF-003", 3, 165000, "2026-11-13"),
    SeedSale("TEA-003", 2, 135000, "2026-11-15"),
    SeedSale("KIT-001", 3, 195000, "2026-11-17"),
    SeedSale("TEA-002", 2, 78050, "2026-11-19"),
    SeedSale("BRW-002", 1, 420000, "2026-11-21"),
    SeedSale("COF-004", 1, 215000, "2026-11-23"),
    SeedSale("KIT-005", 2, 480000, "2026-11-25"),
    SeedSale("KIT-002", 2, 110000, "2026-11-27"),
    SeedSale("COF-001", 3, 185000, "2026-11-28"),
    SeedSale("BRW-003", 1, 780000, "2026-11-30"),
    # December 2026 (16 sales)
    SeedSale("TEA-001", 4, 115000, "2026-12-01"),
    SeedSale("COF-001", 5, 185000, "2026-12-03"),
    SeedSale("KIT-003", 6, 55000, "2026-12-04"),
    SeedSale("COF-002", 2, 240000, "2026-12-06"),
    SeedSale("BRW-001", 1, 265000, "2026-12-07"),
    SeedSale("TEA-002", 4, 78050, "2026-12-08"),
    SeedSale("COF-003", 2, 165000, "2026-12-10"),
    SeedSale("KIT-001", 2, 195000, "2026-12-11"),
    SeedSale("BRW-004", 1, 950000, "2026-12-12"),
    SeedSale("TEA-003", 3, 135000, "2026-12-14"),
    SeedSale("COF-004", 2, 215000, "2026-12-15"),
    SeedSale("KIT-002", 5, 110000, "2026-12-16"),
    SeedSale("BRW-002", 1, 420000, "2026-12-17"),
    SeedSale("KIT-005", 1, 480000, "2026-12-18"),
    SeedSale("BRW-003", 1, 780000, "2026-12-19"),
    SeedSale("COF-001", 2, 185000, "2026-12-20"),
)


def seed_database(
    db_path: str | Path | None = None,
    *,
    reset: bool = False,
    products: Sequence[SeedProduct] = SAMPLE_PRODUCTS,
    sales: Sequence[SeedSale] = SAMPLE_SALES,
) -> SeedResult:
    """Create schema if needed and atomically populate sample data.

    Idempotent by default: if ``products`` or ``sales`` already contain rows and
    ``reset`` is ``False``, no data is modified or duplicated.
    """
    target_path = get_db_path(db_path)

    with open_read_write_connection(target_path) as conn:
        init_schema(conn)

        existing_products = int(
            conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        )
        existing_sales = int(
            conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        )

        if (existing_products > 0 or existing_sales > 0) and not reset:
            return SeedResult(
                db_path=target_path,
                seeded=False,
                products_count=existing_products,
                sales_count=existing_sales,
                reset_performed=False,
            )

        # Delete (on explicit reset) and re-insert inside a single transaction so
        # any error rolls back the entire seed operation atomically.
        if reset:
            conn.execute("DELETE FROM sales")
            conn.execute("DELETE FROM products")

        conn.executemany(
            """
            INSERT INTO products (sku, name, price_minor, stock_quantity, reorder_level)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    product.sku,
                    product.name,
                    product.price_minor,
                    product.stock_quantity,
                    product.reorder_level,
                )
                for product in products
            ],
        )

        sku_to_id = {
            str(row["sku"]).upper(): int(row["id"])
            for row in conn.execute("SELECT id, sku FROM products").fetchall()
        }

        sale_rows: list[tuple[int, int, int, str]] = []
        for sale in sales:
            product_id = sku_to_id.get(sale.sku.strip().upper())
            if product_id is None:
                raise ValueError(f"Seed sale references unknown SKU: {sale.sku}")
            sale_rows.append(
                (product_id, sale.quantity, sale.unit_price_minor, sale.sale_date)
            )

        conn.executemany(
            """
            INSERT INTO sales (product_id, quantity, unit_price_minor, sale_date)
            VALUES (?, ?, ?, ?)
            """,
            sale_rows,
        )

    return SeedResult(
        db_path=target_path,
        seeded=True,
        products_count=len(products),
        sales_count=len(sales),
        reset_performed=reset,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for the seed script."""
    parser = argparse.ArgumentParser(
        description="Seed the Inventory & Sales SQLite database with deterministic sample data."
    )
    parser.add_argument(
        "--db-path",
        default=None,
        help="Optional path to the SQLite database file (defaults to INVENTORY_DB_PATH or project data/inventory.db).",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Explicitly delete existing products and sales before re-seeding.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for seeding the SQLite database."""
    args = build_arg_parser().parse_args(argv)
    result = seed_database(db_path=args.db_path, reset=args.reset)

    if not result.seeded:
        print(
            f"Database already populated ({result.products_count} products, "
            f"{result.sales_count} sales) at {result.db_path}. "
            "Skipped seeding (use --reset to overwrite)."
        )
    elif result.reset_performed:
        print(
            f"Reset and seeded {result.products_count} products and "
            f"{result.sales_count} sales into {result.db_path}."
        )
    else:
        print(
            f"Seeded {result.products_count} products and "
            f"{result.sales_count} sales into {result.db_path}."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
