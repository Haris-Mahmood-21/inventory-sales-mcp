"""SQLite schema, read-only connection management, and parameterized queries."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from inventory_sales_mcp.config import (
    DEFAULT_LOW_STOCK_LIMIT,
    DEFAULT_SEARCH_LIMIT,
    DEFAULT_TOP_N,
    get_db_path,
)
from inventory_sales_mcp.errors import DatabaseNotFoundError, DatabaseQueryError

SCHEMA_SQL: Final[str] = """
CREATE TABLE IF NOT EXISTS products (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    sku            TEXT    NOT NULL UNIQUE COLLATE NOCASE
                           CHECK (LENGTH(TRIM(sku)) > 0),
    name           TEXT    NOT NULL
                           CHECK (LENGTH(TRIM(name)) > 0),
    price_minor    INTEGER NOT NULL
                           CHECK (price_minor >= 0),
    stock_quantity INTEGER NOT NULL
                           CHECK (stock_quantity >= 0),
    reorder_level  INTEGER NOT NULL
                           CHECK (reorder_level >= 0)
);

CREATE TABLE IF NOT EXISTS sales (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id       INTEGER NOT NULL
                             REFERENCES products(id) ON DELETE RESTRICT,
    quantity         INTEGER NOT NULL
                             CHECK (quantity > 0),
    unit_price_minor INTEGER NOT NULL
                             CHECK (unit_price_minor >= 0),
    sale_date        TEXT    NOT NULL
                             CHECK (sale_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
);

CREATE INDEX IF NOT EXISTS idx_products_name
    ON products(name COLLATE NOCASE);

CREATE INDEX IF NOT EXISTS idx_products_low_stock
    ON products(stock_quantity, reorder_level);

CREATE INDEX IF NOT EXISTS idx_sales_product_id
    ON sales(product_id);

CREATE INDEX IF NOT EXISTS idx_sales_sale_date
    ON sales(sale_date);
"""


@dataclass(frozen=True, slots=True)
class ProductRow:
    """Raw product row with integer minor-unit price."""

    sku: str
    name: str
    price_minor: int
    stock_quantity: int
    reorder_level: int


@dataclass(frozen=True, slots=True)
class ProductDetailRow:
    """Raw product row joined with lifetime sales totals in minor units."""

    sku: str
    name: str
    price_minor: int
    stock_quantity: int
    reorder_level: int
    total_units_sold: int
    total_revenue_minor: int
    last_sale_date: str | None


@dataclass(frozen=True, slots=True)
class SearchProductsQueryResult:
    """Paginated product search rows and total matching row count."""

    rows: tuple[ProductRow, ...]
    total_matches: int


@dataclass(frozen=True, slots=True)
class LowStockQueryResult:
    """Urgency-ordered low-stock rows with aggregate counts."""

    rows: tuple[ProductRow, ...]
    total_low_stock: int
    out_of_stock_count: int


@dataclass(frozen=True, slots=True)
class ProductSalesRow:
    """Per-product sales aggregate with integer minor-unit revenue."""

    sku: str
    name: str
    units_sold: int
    transaction_count: int
    revenue_minor: int


@dataclass(frozen=True, slots=True)
class SalesSummaryQueryResult:
    """Sales totals and top-product breakdown in integer minor units."""

    resolved_sku: str | None
    total_transactions: int
    total_units_sold: int
    total_revenue_minor: int
    top_products: tuple[ProductSalesRow, ...]


def escape_like_pattern(term: str) -> str:
    """Escape LIKE metacharacters so user search input matches literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_readonly_uri(path: Path) -> str:
    """Build a percent-encoded SQLite read-only file URI."""
    return f"{path.resolve().as_uri()}?mode=ro"


@contextmanager
def open_read_only_connection(
    db_path: str | Path | None = None,
) -> Iterator[sqlite3.Connection]:
    """Open an existing SQLite database in strict read-only mode.

    Raises DatabaseNotFoundError without creating a file when the database does
    not exist, enforces read-only access via both ``?mode=ro`` and
    ``PRAGMA query_only = ON``, and always closes the connection on exit.
    """
    path = get_db_path(db_path)
    if not path.is_file():
        raise DatabaseNotFoundError(path)

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(_to_readonly_uri(path), uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA query_only = ON;")
    except sqlite3.Error as exc:
        if conn is not None:
            conn.close()
        raise DatabaseQueryError(
            f"Failed to open read-only database at {path}: {exc}"
        ) from None

    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def open_read_write_connection(
    db_path: str | Path | None = None,
) -> Iterator[sqlite3.Connection]:
    """Open a read-write SQLite connection for seeding and test fixtures only.

    Commits on clean exit, rolls back on exception, and always closes the
    connection afterwards.
    """
    path = get_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    """Create tables and indexes idempotently and re-enable foreign keys."""
    conn.executescript(SCHEMA_SQL)
    conn.execute("PRAGMA foreign_keys = ON;")


def _row_to_product(row: sqlite3.Row) -> ProductRow:
    return ProductRow(
        sku=row["sku"],
        name=row["name"],
        price_minor=row["price_minor"],
        stock_quantity=row["stock_quantity"],
        reorder_level=row["reorder_level"],
    )


def search_products_db(
    *,
    query: str | None = None,
    in_stock_only: bool = False,
    limit: int = DEFAULT_SEARCH_LIMIT,
    db_path: str | Path | None = None,
) -> SearchProductsQueryResult:
    """Search products by partial name or SKU with optional stock filtering."""
    clauses: list[str] = []
    params: list[object] = []

    if query is not None:
        like_value = f"%{escape_like_pattern(query)}%"
        clauses.append(
            "(name LIKE ? ESCAPE '\\' COLLATE NOCASE OR sku LIKE ? ESCAPE '\\' COLLATE NOCASE)"
        )
        params.extend([like_value, like_value])

    if in_stock_only:
        clauses.append("stock_quantity > 0")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with open_read_only_connection(db_path) as conn:
        try:
            count_row = conn.execute(
                f"SELECT COUNT(*) AS total FROM products {where_sql}",
                params,
            ).fetchone()
            total_matches = int(count_row["total"]) if count_row is not None else 0

            rows = conn.execute(
                f"""
                SELECT sku, name, price_minor, stock_quantity, reorder_level
                FROM products
                {where_sql}
                ORDER BY sku ASC
                LIMIT ?
                """,
                [*params, limit],
            ).fetchall()
        except sqlite3.Error as exc:
            raise DatabaseQueryError(f"search_products query failed: {exc}") from None

    return SearchProductsQueryResult(
        rows=tuple(_row_to_product(row) for row in rows),
        total_matches=total_matches,
    )


def get_product_by_sku_db(
    sku: str,
    *,
    db_path: str | Path | None = None,
) -> ProductRow | None:
    """Fetch a single product by exact SKU (case-insensitive)."""
    with open_read_only_connection(db_path) as conn:
        try:
            row = conn.execute(
                """
                SELECT sku, name, price_minor, stock_quantity, reorder_level
                FROM products
                WHERE sku = ?
                """,
                (sku,),
            ).fetchone()
        except sqlite3.Error as exc:
            raise DatabaseQueryError(
                f"get_product_by_sku query failed: {exc}"
            ) from None

    return _row_to_product(row) if row is not None else None


def get_product_detail_db(
    sku: str,
    *,
    db_path: str | Path | None = None,
) -> ProductDetailRow | None:
    """Fetch a single product joined with its lifetime sales aggregates."""
    with open_read_only_connection(db_path) as conn:
        try:
            row = conn.execute(
                """
                SELECT
                    p.sku,
                    p.name,
                    p.price_minor,
                    p.stock_quantity,
                    p.reorder_level,
                    COALESCE(SUM(s.quantity), 0) AS total_units_sold,
                    COALESCE(SUM(s.quantity * s.unit_price_minor), 0) AS total_revenue_minor,
                    MAX(s.sale_date) AS last_sale_date
                FROM products p
                LEFT JOIN sales s ON s.product_id = p.id
                WHERE p.sku = ?
                GROUP BY p.id, p.sku, p.name, p.price_minor, p.stock_quantity, p.reorder_level
                """,
                (sku,),
            ).fetchone()
        except sqlite3.Error as exc:
            raise DatabaseQueryError(
                f"get_product_detail query failed: {exc}"
            ) from None

    if row is None:
        return None

    return ProductDetailRow(
        sku=row["sku"],
        name=row["name"],
        price_minor=int(row["price_minor"]),
        stock_quantity=int(row["stock_quantity"]),
        reorder_level=int(row["reorder_level"]),
        total_units_sold=int(row["total_units_sold"]),
        total_revenue_minor=int(row["total_revenue_minor"]),
        last_sale_date=row["last_sale_date"],
    )


def list_low_stock_db(
    *,
    include_out_of_stock: bool = True,
    limit: int = DEFAULT_LOW_STOCK_LIMIT,
    db_path: str | Path | None = None,
) -> LowStockQueryResult:
    """List products at or below reorder_level ordered by restock urgency."""
    where_sql = "WHERE stock_quantity <= reorder_level"
    if not include_out_of_stock:
        where_sql += " AND stock_quantity > 0"

    with open_read_only_connection(db_path) as conn:
        try:
            counts = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_low_stock,
                    COALESCE(SUM(CASE WHEN stock_quantity = 0 THEN 1 ELSE 0 END), 0)
                        AS out_of_stock_count
                FROM products
                {where_sql}
                """
            ).fetchone()

            rows = conn.execute(
                f"""
                SELECT sku, name, price_minor, stock_quantity, reorder_level
                FROM products
                {where_sql}
                ORDER BY
                    CASE WHEN stock_quantity = 0 THEN 0 ELSE 1 END ASC,
                    (reorder_level - stock_quantity) DESC,
                    stock_quantity ASC,
                    sku ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        except sqlite3.Error as exc:
            raise DatabaseQueryError(f"list_low_stock query failed: {exc}") from None

    return LowStockQueryResult(
        rows=tuple(_row_to_product(row) for row in rows),
        total_low_stock=int(counts["total_low_stock"]) if counts is not None else 0,
        out_of_stock_count=int(counts["out_of_stock_count"]) if counts is not None else 0,
    )


def get_sales_summary_db(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    sku: str | None = None,
    top_n: int = DEFAULT_TOP_N,
    db_path: str | Path | None = None,
) -> SalesSummaryQueryResult | None:
    """Aggregate sales totals and top-selling products for optional filters.

    Returns ``None`` when ``sku`` is provided but does not exist in ``products``.
    """
    with open_read_only_connection(db_path) as conn:
        try:
            resolved_sku: str | None = None
            clauses: list[str] = []
            params: list[object] = []

            if sku is not None:
                product_row = conn.execute(
                    "SELECT id, sku FROM products WHERE sku = ?",
                    (sku,),
                ).fetchone()
                if product_row is None:
                    return None
                resolved_sku = str(product_row["sku"])
                clauses.append("s.product_id = ?")
                params.append(int(product_row["id"]))

            if start_date is not None:
                clauses.append("s.sale_date >= ?")
                params.append(start_date)

            if end_date is not None:
                clauses.append("s.sale_date <= ?")
                params.append(end_date)

            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

            totals = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_transactions,
                    COALESCE(SUM(s.quantity), 0) AS total_units_sold,
                    COALESCE(SUM(s.quantity * s.unit_price_minor), 0) AS total_revenue_minor
                FROM sales s
                {where_sql}
                """,
                params,
            ).fetchone()

            top_rows = conn.execute(
                f"""
                SELECT
                    p.sku,
                    p.name,
                    SUM(s.quantity) AS units_sold,
                    COUNT(*) AS transaction_count,
                    SUM(s.quantity * s.unit_price_minor) AS revenue_minor
                FROM sales s
                JOIN products p ON p.id = s.product_id
                {where_sql}
                GROUP BY p.id, p.sku, p.name
                ORDER BY revenue_minor DESC, units_sold DESC, p.sku ASC
                LIMIT ?
                """,
                [*params, top_n],
            ).fetchall()
        except sqlite3.Error as exc:
            raise DatabaseQueryError(
                f"get_sales_summary query failed: {exc}"
            ) from None

    return SalesSummaryQueryResult(
        resolved_sku=resolved_sku,
        total_transactions=int(totals["total_transactions"]) if totals is not None else 0,
        total_units_sold=int(totals["total_units_sold"]) if totals is not None else 0,
        total_revenue_minor=int(totals["total_revenue_minor"]) if totals is not None else 0,
        top_products=tuple(
            ProductSalesRow(
                sku=str(row["sku"]),
                name=str(row["name"]),
                units_sold=int(row["units_sold"]),
                transaction_count=int(row["transaction_count"]),
                revenue_minor=int(row["revenue_minor"]),
            )
            for row in top_rows
        ),
    )
