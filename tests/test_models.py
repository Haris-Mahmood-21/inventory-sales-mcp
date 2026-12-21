"""Tests for Pydantic models, semantic validators, and PKR conversion helpers."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from inventory_sales_mcp.config import (
    CURRENCY_CODE,
    DEFAULT_LOW_STOCK_LIMIT,
    DEFAULT_SEARCH_LIMIT,
    DEFAULT_TOP_N,
    MAX_LIST_LIMIT,
    MAX_TOP_N,
)
from inventory_sales_mcp.errors import InputValidationError
from inventory_sales_mcp.models import (
    QUERY_MAX_LENGTH,
    SKU_MAX_LENGTH,
    CheckStockParams,
    GetProductParams,
    GetSalesSummaryParams,
    ListLowStockParams,
    LowStockItem,
    LowStockResult,
    ProductDetail,
    ProductSalesBreakdown,
    ProductSummary,
    SalesSummaryResult,
    SearchProductsParams,
    SearchProductsResult,
    StockCheckResult,
    average_minor_units,
    classify_stock_status,
    minor_to_major,
    normalize_search_query,
    normalize_sku,
    parse_iso_date,
    validate_date_range,
)


@pytest.mark.parametrize(
    ("minor_units", "expected"),
    [
        (0, 0.0),
        (50, 0.5),
        (100, 1.0),
        (19999, 199.99),
        (125050, 1250.5),
    ],
)
def test_minor_to_major_valid(minor_units: int, expected: float) -> None:
    assert minor_to_major(minor_units) == expected


@pytest.mark.parametrize("bad_value", [-1, -100])
def test_minor_to_major_rejects_negative(bad_value: int) -> None:
    with pytest.raises(ValueError, match="non-negative"):
        minor_to_major(bad_value)


@pytest.mark.parametrize("bad_value", [True, False, 12.5, "100"])
def test_minor_to_major_rejects_non_int(bad_value: object) -> None:
    with pytest.raises(TypeError, match="must be an integer"):
        minor_to_major(bad_value)  # type: ignore[arg-type]


def test_average_minor_units() -> None:
    assert average_minor_units(0, 0) == 0
    assert average_minor_units(5000, 0) == 0
    assert average_minor_units(1000, 4) == 250
    assert average_minor_units(5, 2) == 3  # half-up rounding
    assert average_minor_units(1, 2) == 1  # half-up rounding
    with pytest.raises(ValueError):
        average_minor_units(-1, 2)
    with pytest.raises(TypeError):
        average_minor_units(100, True)


@pytest.mark.parametrize(
    ("stock", "reorder", "expected"),
    [
        (0, 5, "out_of_stock"),
        (0, 0, "out_of_stock"),
        (3, 5, "low_stock"),
        (5, 5, "low_stock"),
        (6, 5, "in_stock"),
        (1, 0, "in_stock"),
    ],
)
def test_classify_stock_status(stock: int, reorder: int, expected: str) -> None:
    assert classify_stock_status(stock, reorder) == expected


def test_normalize_sku() -> None:
    assert normalize_sku("  cof-001 ") == "COF-001"
    with pytest.raises(InputValidationError, match="must not be empty"):
        normalize_sku("   ")
    with pytest.raises(InputValidationError, match="maximum length"):
        normalize_sku("A" * (SKU_MAX_LENGTH + 1))


def test_normalize_search_query() -> None:
    assert normalize_search_query(None) is None
    assert normalize_search_query("  espresso roast  ") == "espresso roast"
    with pytest.raises(InputValidationError, match="must not be blank"):
        normalize_search_query("   \t ")
    with pytest.raises(InputValidationError, match="maximum length"):
        normalize_search_query("q" * (QUERY_MAX_LENGTH + 1))


@pytest.mark.parametrize("valid_date", ["2026-01-01", " 2024-02-29 ", "2026-12-31"])
def test_parse_iso_date_valid(valid_date: str) -> None:
    assert parse_iso_date(valid_date) == valid_date.strip()


@pytest.mark.parametrize(
    "impossible_date",
    [
        "2026-02-30",
        "2025-02-29",
        "2026-04-31",
        "2026-13-01",
        "2026-00-10",
        "2026-01-00",
    ],
)
def test_parse_iso_date_rejects_impossible_calendar_dates(impossible_date: str) -> None:
    with pytest.raises(InputValidationError, match="calendar date does not exist"):
        parse_iso_date(impossible_date, field_name="start_date")


@pytest.mark.parametrize(
    "bad_format",
    ["2026/02/01", "2026-2-1", "20260201", "2026-02-01T10:00:00", "", "not-a-date"],
)
def test_parse_iso_date_rejects_bad_formats(bad_format: str) -> None:
    with pytest.raises(InputValidationError, match="YYYY-MM-DD"):
        parse_iso_date(bad_format, field_name="end_date")


def test_validate_date_range() -> None:
    assert validate_date_range(None, None) == (None, None)
    assert validate_date_range("2026-11-01", None) == ("2026-11-01", None)
    assert validate_date_range(None, "2026-11-30") == (None, "2026-11-30")
    assert validate_date_range("2026-11-15", "2026-11-15") == ("2026-11-15", "2026-11-15")
    assert validate_date_range("2026-10-01", "2026-12-01") == ("2026-10-01", "2026-12-01")

    with pytest.raises(InputValidationError, match="Swap the dates"):
        validate_date_range("2026-12-01", "2026-11-01")


def test_input_models_defaults_and_bounds() -> None:
    search = SearchProductsParams()
    assert search.query is None
    assert search.in_stock_only is False
    assert search.limit == DEFAULT_SEARCH_LIMIT

    low = ListLowStockParams()
    assert low.include_out_of_stock is True
    assert low.limit == DEFAULT_LOW_STOCK_LIMIT

    summary = GetSalesSummaryParams()
    assert summary.start_date is None
    assert summary.end_date is None
    assert summary.sku is None
    assert summary.top_n == DEFAULT_TOP_N

    assert GetProductParams(sku=" tea-01 ").sku == "TEA-01"
    assert CheckStockParams(sku="tea-01", requested_quantity=3).sku == "TEA-01"
    assert GetSalesSummaryParams(sku=" cof-002 ").sku == "COF-002"

    with pytest.raises(ValidationError):
        SearchProductsParams(limit=0)
    with pytest.raises(ValidationError):
        SearchProductsParams(limit=MAX_LIST_LIMIT + 1)
    with pytest.raises(ValidationError):
        ListLowStockParams(limit=MAX_LIST_LIMIT + 1)
    with pytest.raises(ValidationError):
        CheckStockParams(sku="COF-001", requested_quantity=0)
    with pytest.raises(ValidationError):
        GetSalesSummaryParams(top_n=0)
    with pytest.raises(ValidationError):
        GetSalesSummaryParams(top_n=MAX_TOP_N + 1)


def test_input_models_propagate_input_validation_error() -> None:
    with pytest.raises(InputValidationError, match="must not be blank"):
        SearchProductsParams(query="   ")
    with pytest.raises(InputValidationError, match="must not be empty"):
        GetProductParams(sku="  ")
    with pytest.raises(InputValidationError, match="calendar date does not exist"):
        GetSalesSummaryParams(start_date="2026-02-30")
    with pytest.raises(InputValidationError, match="Swap the dates"):
        GetSalesSummaryParams(start_date="2026-12-10", end_date="2026-12-01")


def test_output_models_and_pkr_factories() -> None:
    summary_item = ProductSummary.from_minor_units(
        sku="COF-001",
        name="House Espresso Blend 250g",
        price_minor=145050,
        stock_quantity=12,
        reorder_level=5,
    )
    assert summary_item.currency == CURRENCY_CODE == "PKR"
    assert summary_item.price == 1450.5
    assert summary_item.stock_status == "in_stock"

    search_result = SearchProductsResult(
        products=[summary_item],
        total_matches=1,
        returned_count=1,
        truncated=False,
        message="Found 1 product.",
    )
    assert search_result.model_dump(mode="json")["products"][0]["currency"] == "PKR"

    detail = ProductDetail.from_minor_units(
        sku="COF-001",
        name="House Espresso Blend 250g",
        price_minor=145050,
        stock_quantity=4,
        reorder_level=5,
        total_units_sold=10,
        total_revenue_minor=1400000,
        last_sale_date="2026-12-15",
    )
    assert detail.price == 1450.5
    assert detail.total_revenue == 14000.0
    assert detail.stock_status == "low_stock"
    assert detail.needs_reorder is True
    assert detail.units_above_reorder == 0

    stock_no_req = StockCheckResult.from_stock(
        sku="COF-002",
        name="Pour Over Kettle",
        stock_quantity=10,
        reorder_level=3,
        message="10 units available.",
    )
    assert stock_no_req.can_fulfill is None
    assert stock_no_req.shortfall is None

    stock_short = StockCheckResult.from_stock(
        sku="COF-002",
        name="Pour Over Kettle",
        stock_quantity=3,
        reorder_level=5,
        requested_quantity=7,
        message="Short by 4 units.",
    )
    assert stock_short.can_fulfill is False
    assert stock_short.shortfall == 4
    assert stock_short.needs_reorder is True

    low_item = LowStockItem(
        sku="TEA-001",
        name="Green Tea Tin",
        stock_quantity=0,
        reorder_level=5,
        deficit=5,
        stock_status="out_of_stock",
    )
    low_result = LowStockResult(
        items=[low_item],
        total_low_stock=1,
        out_of_stock_count=1,
        returned_count=1,
        truncated=False,
        message="1 item needs restock.",
    )
    assert low_result.out_of_stock_count == 1

    breakdown = ProductSalesBreakdown.from_minor_units(
        sku="COF-001",
        name="House Espresso Blend 250g",
        units_sold=4,
        transaction_count=2,
        revenue_minor=580200,
    )
    assert breakdown.revenue == 5802.0

    sales_zero = SalesSummaryResult.from_minor_units(
        total_transactions=0,
        total_units_sold=0,
        total_revenue_minor=0,
        top_products=[],
        message="No sales found.",
    )
    assert sales_zero.currency == "PKR"
    assert sales_zero.average_transaction_value == 0.0

    sales_nonzero = SalesSummaryResult.from_minor_units(
        start_date="2026-10-01",
        end_date="2026-12-31",
        total_transactions=3,
        total_units_sold=5,
        total_revenue_minor=100000,
        top_products=[breakdown],
        message="3 transactions.",
    )
    assert sales_nonzero.total_revenue == 1000.0
    assert sales_nonzero.average_transaction_value == 333.33


def test_models_have_sku_only_and_removed_fields_absent() -> None:
    forbidden = {"product_id", "min_price", "max_price", "threshold_override"}
    all_models = [
        SearchProductsParams,
        GetProductParams,
        CheckStockParams,
        ListLowStockParams,
        GetSalesSummaryParams,
        ProductSummary,
        SearchProductsResult,
        ProductDetail,
        StockCheckResult,
        LowStockItem,
        LowStockResult,
        ProductSalesBreakdown,
        SalesSummaryResult,
    ]
    for model_cls in all_models:
        fields = set(model_cls.model_fields)
        assert fields.isdisjoint(forbidden), f"{model_cls.__name__} has {fields & forbidden}"
        schema = model_cls.model_json_schema()
        assert schema["type"] == "object"
