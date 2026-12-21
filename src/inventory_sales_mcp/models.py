"""Pydantic input validation models, structured outputs, and PKR conversion helpers."""

from __future__ import annotations

import datetime
import re
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from inventory_sales_mcp.config import (
    CURRENCY_CODE,
    DEFAULT_LOW_STOCK_LIMIT,
    DEFAULT_SEARCH_LIMIT,
    DEFAULT_TOP_N,
    MAX_LIST_LIMIT,
    MAX_TOP_N,
    MINOR_UNITS_PER_MAJOR,
)
from inventory_sales_mcp.errors import InputValidationError

SKU_MAX_LENGTH = 32
QUERY_MAX_LENGTH = 100
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

StockStatus = Literal["out_of_stock", "low_stock", "in_stock"]
LowStockStatus = Literal["out_of_stock", "low_stock"]


def _require_non_negative_int(value: int, field_name: str) -> int:
    """Validate that a value is a non-negative int and not a bool."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} must be an integer, got {type(value).__name__}.")
    if value < 0:
        raise ValueError(f"{field_name} must be non-negative, got {value}.")
    return value


def minor_to_major(minor_units: int) -> float:
    """Convert integer PKR minor units (paisa) to a 2-decimal PKR amount.

    This is the single place in the codebase that converts stored minor units
    to major currency amounts for tool responses.
    """
    validated = _require_non_negative_int(minor_units, "minor_units")
    amount = (Decimal(validated) / Decimal(MINOR_UNITS_PER_MAJOR)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    return float(amount)


def average_minor_units(total_minor: int, count: int) -> int:
    """Compute a rounded average in integer minor units (0 when count is 0)."""
    validated_total = _require_non_negative_int(total_minor, "total_minor")
    validated_count = _require_non_negative_int(count, "count")
    if validated_count == 0:
        return 0
    avg = (Decimal(validated_total) / Decimal(validated_count)).quantize(
        Decimal("1"),
        rounding=ROUND_HALF_UP,
    )
    return int(avg)


def classify_stock_status(stock_quantity: int, reorder_level: int) -> StockStatus:
    """Classify a product's stock status from its quantity and reorder level."""
    if stock_quantity == 0:
        return "out_of_stock"
    if stock_quantity <= reorder_level:
        return "low_stock"
    return "in_stock"


def normalize_sku(sku: str) -> str:
    """Trim and uppercase a SKU, rejecting blank or overly long values."""
    cleaned = sku.strip()
    if not cleaned:
        raise InputValidationError(
            "SKU must not be empty",
            "Provide a non-empty SKU (e.g., 'COF-001') or call search_products to browse the catalog",
        )
    if len(cleaned) > SKU_MAX_LENGTH:
        raise InputValidationError(
            f"SKU exceeds maximum length of {SKU_MAX_LENGTH} characters",
            "Shorten the SKU or call search_products to find a valid product SKU",
        )
    return cleaned.upper()


def normalize_search_query(query: str | None) -> str | None:
    """Trim a search query, rejecting whitespace-only or overly long strings."""
    if query is None:
        return None
    cleaned = query.strip()
    if not cleaned:
        raise InputValidationError(
            "Search query must not be blank when provided",
            "Provide a product name or SKU keyword, or omit query to browse the catalog",
        )
    if len(cleaned) > QUERY_MAX_LENGTH:
        raise InputValidationError(
            f"Search query exceeds maximum length of {QUERY_MAX_LENGTH} characters",
            "Use a shorter keyword or SKU fragment and retry",
        )
    return cleaned


def parse_iso_date(value: str, field_name: str = "date") -> str:
    """Validate a strict YYYY-MM-DD calendar date and return the trimmed string."""
    cleaned = value.strip()
    if not _ISO_DATE_RE.fullmatch(cleaned):
        raise InputValidationError(
            f"Invalid {field_name} '{value}': expected format YYYY-MM-DD",
            f"Provide a valid calendar date such as '2026-11-15' for {field_name} and retry",
        )
    try:
        datetime.date.fromisoformat(cleaned)
    except ValueError:
        raise InputValidationError(
            f"Invalid {field_name} '{cleaned}': calendar date does not exist",
            f"Provide a real calendar date in YYYY-MM-DD format for {field_name} and retry",
        ) from None
    return cleaned


def validate_date_range(
    start_date: str | None,
    end_date: str | None,
) -> tuple[str | None, str | None]:
    """Validate optional start/end dates and ensure start_date <= end_date."""
    parsed_start = (
        parse_iso_date(start_date, field_name="start_date")
        if start_date is not None
        else None
    )
    parsed_end = (
        parse_iso_date(end_date, field_name="end_date")
        if end_date is not None
        else None
    )
    if parsed_start is not None and parsed_end is not None and parsed_start > parsed_end:
        raise InputValidationError(
            f"start_date ({parsed_start}) must be on or before end_date ({parsed_end})",
            "Swap the dates or omit one bound and retry",
        )
    return parsed_start, parsed_end


# ---------------------------------------------------------------------------
# Shared parameter type aliases (reused by both *Params models and MCP tools)
# ---------------------------------------------------------------------------

SearchQueryParam = Annotated[
    str | None,
    Field(
        description=(
            "Optional partial product name or SKU to match (case-insensitive). "
            "Omit to browse the catalog."
        )
    ),
]
InStockOnlyParam = Annotated[
    bool,
    Field(description="When true, return only products with stock_quantity > 0."),
]
SearchLimitParam = Annotated[
    int,
    Field(
        ge=1,
        le=MAX_LIST_LIMIT,
        description=f"Maximum number of products to return (1 to {MAX_LIST_LIMIT}).",
    ),
]
SkuParam = Annotated[
    str,
    Field(description="Exact product SKU (case-insensitive, e.g., 'COF-001')."),
]
OptionalSkuParam = Annotated[
    str | None,
    Field(description="Optional exact product SKU filter (case-insensitive)."),
]
RequestedQuantityParam = Annotated[
    int | None,
    Field(
        ge=1,
        description="Optional quantity to check fulfillment against (must be >= 1).",
    ),
]
IncludeOutOfStockParam = Annotated[
    bool,
    Field(description="When false, exclude products with zero stock."),
]
LowStockLimitParam = Annotated[
    int,
    Field(
        ge=1,
        le=MAX_LIST_LIMIT,
        description=f"Maximum number of low-stock items to return (1 to {MAX_LIST_LIMIT}).",
    ),
]
StartDateParam = Annotated[
    str | None,
    Field(description="Optional inclusive start date in YYYY-MM-DD format."),
]
EndDateParam = Annotated[
    str | None,
    Field(description="Optional inclusive end date in YYYY-MM-DD format."),
]
TopNParam = Annotated[
    int,
    Field(
        ge=1,
        le=MAX_TOP_N,
        description=f"Maximum number of top-selling products to include (1 to {MAX_TOP_N}).",
    ),
]


# ---------------------------------------------------------------------------
# Tool input parameter models
# ---------------------------------------------------------------------------


class SearchProductsParams(BaseModel):
    """Validated inputs for the search_products tool."""

    query: SearchQueryParam = None
    in_stock_only: InStockOnlyParam = False
    limit: SearchLimitParam = DEFAULT_SEARCH_LIMIT

    @model_validator(mode="after")
    def _validate_query(self) -> SearchProductsParams:
        self.query = normalize_search_query(self.query)
        return self


class GetProductParams(BaseModel):
    """Validated inputs for the get_product tool."""

    sku: SkuParam

    @model_validator(mode="after")
    def _validate_sku(self) -> GetProductParams:
        self.sku = normalize_sku(self.sku)
        return self


class CheckStockParams(BaseModel):
    """Validated inputs for the check_stock tool."""

    sku: SkuParam
    requested_quantity: RequestedQuantityParam = None

    @model_validator(mode="after")
    def _validate_sku(self) -> CheckStockParams:
        self.sku = normalize_sku(self.sku)
        return self


class ListLowStockParams(BaseModel):
    """Validated inputs for the list_low_stock tool."""

    include_out_of_stock: IncludeOutOfStockParam = True
    limit: LowStockLimitParam = DEFAULT_LOW_STOCK_LIMIT


class GetSalesSummaryParams(BaseModel):
    """Validated inputs for the get_sales_summary tool."""

    start_date: StartDateParam = None
    end_date: EndDateParam = None
    sku: OptionalSkuParam = None
    top_n: TopNParam = DEFAULT_TOP_N

    @model_validator(mode="after")
    def _validate_filters(self) -> GetSalesSummaryParams:
        self.start_date, self.end_date = validate_date_range(
            self.start_date, self.end_date
        )
        if self.sku is not None:
            self.sku = normalize_sku(self.sku)
        return self


# ---------------------------------------------------------------------------
# Structured output models
# ---------------------------------------------------------------------------


class ProductSummary(BaseModel):
    """Catalog summary entry for a single product."""

    sku: str = Field(..., description="Unique product SKU.")
    name: str = Field(..., description="Display name of the product.")
    price: float = Field(..., ge=0, description=f"Unit price in {CURRENCY_CODE}.")
    currency: str = Field(default=CURRENCY_CODE, description="ISO currency code.")
    stock_quantity: int = Field(..., ge=0, description="Current units on hand.")
    reorder_level: int = Field(..., ge=0, description="Reorder threshold in units.")
    stock_status: StockStatus = Field(..., description="Current stock classification.")

    @classmethod
    def from_minor_units(
        cls,
        *,
        sku: str,
        name: str,
        price_minor: int,
        stock_quantity: int,
        reorder_level: int,
    ) -> ProductSummary:
        """Build a ProductSummary from raw integer minor-unit database values."""
        return cls(
            sku=sku,
            name=name,
            price=minor_to_major(price_minor),
            stock_quantity=stock_quantity,
            reorder_level=reorder_level,
            stock_status=classify_stock_status(stock_quantity, reorder_level),
        )


class SearchProductsResult(BaseModel):
    """Structured output for search_products."""

    products: list[ProductSummary] = Field(
        ..., description="Matching products ordered by SKU."
    )
    total_matches: int = Field(..., ge=0, description="Total matching catalog rows.")
    returned_count: int = Field(..., ge=0, description="Number of items returned.")
    truncated: bool = Field(..., description="True when more matches exist than limit.")
    message: str = Field(..., description="Human-readable summary or next-step hint.")


class ProductDetail(BaseModel):
    """Detailed product record including lifetime sales aggregates."""

    sku: str = Field(..., description="Unique product SKU.")
    name: str = Field(..., description="Display name of the product.")
    price: float = Field(..., ge=0, description=f"Current catalog price in {CURRENCY_CODE}.")
    currency: str = Field(default=CURRENCY_CODE, description="ISO currency code.")
    stock_quantity: int = Field(..., ge=0, description="Current units on hand.")
    reorder_level: int = Field(..., ge=0, description="Reorder threshold in units.")
    stock_status: StockStatus = Field(..., description="Current stock classification.")
    needs_reorder: bool = Field(
        ..., description="True when stock_quantity is at or below reorder_level."
    )
    units_above_reorder: int = Field(
        ..., ge=0, description="Units remaining above the reorder level (minimum 0)."
    )
    total_units_sold: int = Field(..., ge=0, description="Lifetime units sold.")
    total_revenue: float = Field(
        ..., ge=0, description=f"Lifetime sales revenue in {CURRENCY_CODE}."
    )
    last_sale_date: str | None = Field(
        default=None, description="Most recent sale date (YYYY-MM-DD), if any."
    )

    @classmethod
    def from_minor_units(
        cls,
        *,
        sku: str,
        name: str,
        price_minor: int,
        stock_quantity: int,
        reorder_level: int,
        total_units_sold: int,
        total_revenue_minor: int,
        last_sale_date: str | None = None,
    ) -> ProductDetail:
        """Build a ProductDetail from raw integer minor-unit database values."""
        return cls(
            sku=sku,
            name=name,
            price=minor_to_major(price_minor),
            stock_quantity=stock_quantity,
            reorder_level=reorder_level,
            stock_status=classify_stock_status(stock_quantity, reorder_level),
            needs_reorder=stock_quantity <= reorder_level,
            units_above_reorder=max(0, stock_quantity - reorder_level),
            total_units_sold=total_units_sold,
            total_revenue=minor_to_major(total_revenue_minor),
            last_sale_date=last_sale_date,
        )


class StockCheckResult(BaseModel):
    """Structured output for check_stock."""

    sku: str = Field(..., description="Unique product SKU.")
    name: str = Field(..., description="Display name of the product.")
    stock_quantity: int = Field(..., ge=0, description="Current units on hand.")
    reorder_level: int = Field(..., ge=0, description="Reorder threshold in units.")
    stock_status: StockStatus = Field(..., description="Current stock classification.")
    needs_reorder: bool = Field(
        ..., description="True when stock_quantity is at or below reorder_level."
    )
    requested_quantity: int | None = Field(
        default=None, description="Requested order quantity, if provided."
    )
    can_fulfill: bool | None = Field(
        default=None,
        description="Whether stock covers requested_quantity (None if not requested).",
    )
    shortfall: int | None = Field(
        default=None,
        description="Units short of requested_quantity (None if not requested).",
    )
    message: str = Field(..., description="Human-readable stock summary.")

    @classmethod
    def from_stock(
        cls,
        *,
        sku: str,
        name: str,
        stock_quantity: int,
        reorder_level: int,
        requested_quantity: int | None = None,
        message: str,
    ) -> StockCheckResult:
        """Build a StockCheckResult with derived fulfillment fields."""
        can_fulfill: bool | None = None
        shortfall: int | None = None
        if requested_quantity is not None:
            can_fulfill = stock_quantity >= requested_quantity
            shortfall = max(0, requested_quantity - stock_quantity)
        return cls(
            sku=sku,
            name=name,
            stock_quantity=stock_quantity,
            reorder_level=reorder_level,
            stock_status=classify_stock_status(stock_quantity, reorder_level),
            needs_reorder=stock_quantity <= reorder_level,
            requested_quantity=requested_quantity,
            can_fulfill=can_fulfill,
            shortfall=shortfall,
            message=message,
        )


class LowStockItem(BaseModel):
    """Low-stock or out-of-stock product entry."""

    sku: str = Field(..., description="Unique product SKU.")
    name: str = Field(..., description="Display name of the product.")
    stock_quantity: int = Field(..., ge=0, description="Current units on hand.")
    reorder_level: int = Field(..., ge=0, description="Reorder threshold in units.")
    deficit: int = Field(
        ..., ge=0, description="Units needed to exceed reorder_level (reorder_level - stock_quantity)."
    )
    stock_status: LowStockStatus = Field(..., description="out_of_stock or low_stock.")


class LowStockResult(BaseModel):
    """Structured output for list_low_stock."""

    items: list[LowStockItem] = Field(
        ..., description="Products needing restock, ordered by urgency."
    )
    total_low_stock: int = Field(
        ..., ge=0, description="Total matching low-stock/out-of-stock products."
    )
    out_of_stock_count: int = Field(
        ..., ge=0, description="Total out-of-stock products among matches."
    )
    returned_count: int = Field(..., ge=0, description="Number of items returned.")
    truncated: bool = Field(..., description="True when more matches exist than limit.")
    message: str = Field(..., description="Human-readable restock summary.")


class ProductSalesBreakdown(BaseModel):
    """Per-product sales aggregate included in sales summaries."""

    sku: str = Field(..., description="Unique product SKU.")
    name: str = Field(..., description="Display name of the product.")
    units_sold: int = Field(..., ge=0, description="Total units sold in period.")
    transaction_count: int = Field(
        ..., ge=0, description="Number of sale records in period."
    )
    revenue: float = Field(..., ge=0, description=f"Revenue in {CURRENCY_CODE}.")

    @classmethod
    def from_minor_units(
        cls,
        *,
        sku: str,
        name: str,
        units_sold: int,
        transaction_count: int,
        revenue_minor: int,
    ) -> ProductSalesBreakdown:
        """Build a ProductSalesBreakdown from raw integer minor-unit revenue."""
        return cls(
            sku=sku,
            name=name,
            units_sold=units_sold,
            transaction_count=transaction_count,
            revenue=minor_to_major(revenue_minor),
        )


class SalesSummaryResult(BaseModel):
    """Structured output for get_sales_summary."""

    start_date: str | None = Field(
        default=None, description="Inclusive start date filter (YYYY-MM-DD), if set."
    )
    end_date: str | None = Field(
        default=None, description="Inclusive end date filter (YYYY-MM-DD), if set."
    )
    sku_filter: str | None = Field(
        default=None, description="Product SKU filter applied, if any."
    )
    currency: str = Field(default=CURRENCY_CODE, description="ISO currency code.")
    total_transactions: int = Field(..., ge=0, description="Matching sale records.")
    total_units_sold: int = Field(..., ge=0, description="Total units sold.")
    total_revenue: float = Field(
        ..., ge=0, description=f"Total revenue in {CURRENCY_CODE}."
    )
    average_transaction_value: float = Field(
        ..., ge=0, description=f"Average revenue per sale record in {CURRENCY_CODE}."
    )
    top_products: list[ProductSalesBreakdown] = Field(
        ..., description="Top-selling products ordered by revenue descending."
    )
    message: str = Field(..., description="Human-readable sales summary.")

    @classmethod
    def from_minor_units(
        cls,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        sku_filter: str | None = None,
        total_transactions: int,
        total_units_sold: int,
        total_revenue_minor: int,
        top_products: Sequence[ProductSalesBreakdown],
        message: str,
    ) -> SalesSummaryResult:
        """Build a SalesSummaryResult from raw integer minor-unit totals."""
        avg_minor = average_minor_units(total_revenue_minor, total_transactions)
        return cls(
            start_date=start_date,
            end_date=end_date,
            sku_filter=sku_filter,
            total_transactions=total_transactions,
            total_units_sold=total_units_sold,
            total_revenue=minor_to_major(total_revenue_minor),
            average_transaction_value=minor_to_major(avg_minor),
            top_products=list(top_products),
            message=message,
        )
