"""Domain exceptions and safe MCP ToolError boundary.

All error messages surfaced to MCP clients follow the pattern:
``<What went wrong>. <What to do next>.``

Internal filesystem paths, raw SQLite errors, and stack traces are logged to
stderr only and never exposed to clients.
"""

from __future__ import annotations

import functools
import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import ParamSpec, TypeVar

from mcp.server.mcpserver.exceptions import ToolError

from inventory_sales_mcp.config import LOGGER_NAME

logger = logging.getLogger(LOGGER_NAME)

P = ParamSpec("P")
R = TypeVar("R")

_UNEXPECTED_ERROR_MESSAGE = (
    "An unexpected error occurred while reading inventory data. "
    "Verify your inputs or try again later."
)


def _format_actionable(reason: str, next_step: str) -> str:
    """Join a problem statement and remediation step as clean sentences."""
    return f"{reason.strip().rstrip('.')}. {next_step.strip().rstrip('.')}."


class InventoryError(Exception):
    """Base exception carrying a safe, client-facing message."""

    def __init__(
        self,
        user_message: str,
        diagnostic_detail: str | None = None,
    ) -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.diagnostic_detail = diagnostic_detail


class InputValidationError(InventoryError):
    """Raised for semantic or cross-field input validation failures."""

    def __init__(self, reason: str, next_step: str) -> None:
        super().__init__(_format_actionable(reason, next_step))


class ProductNotFoundError(InventoryError):
    """Raised when a requested SKU does not exist in the catalog."""

    def __init__(self, sku: str) -> None:
        super().__init__(
            _format_actionable(
                f"No product found with SKU '{sku}'",
                "Call search_products to find valid SKUs or browse the catalog",
            )
        )


class DatabaseNotFoundError(InventoryError):
    """Raised when the SQLite database file is missing."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        detail = f"Database file not found at {db_path}" if db_path is not None else None
        super().__init__(
            user_message=_format_actionable(
                "Inventory database is not initialized",
                "Ask the operator to run the seed script (uv run inventory-sales-seed) "
                "or verify INVENTORY_DB_PATH",
            ),
            diagnostic_detail=detail,
        )


class DatabaseQueryError(InventoryError):
    """Raised when reading from the SQLite database fails."""

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(
            user_message=_format_actionable(
                "Unable to read the inventory database",
                "Ask the operator to verify the database schema or re-run the seed script "
                "(uv run inventory-sales-seed --reset)",
            ),
            diagnostic_detail=detail,
        )


def to_tool_error(exc: Exception) -> ToolError:
    """Convert any exception into a sanitized, actionable MCP ToolError."""
    if isinstance(exc, ToolError):
        return exc

    if isinstance(exc, (DatabaseNotFoundError, DatabaseQueryError)):
        logger.error("%s", exc.diagnostic_detail or exc.user_message)
        return ToolError(exc.user_message)

    if isinstance(exc, InventoryError):
        return ToolError(exc.user_message)

    if isinstance(exc, sqlite3.Error):
        logger.error("SQLite error while executing read-only query", exc_info=exc)
        return ToolError(DatabaseQueryError().user_message)

    logger.error("Unexpected error during MCP tool execution", exc_info=exc)
    return ToolError(_UNEXPECTED_ERROR_MESSAGE)


def handle_tool_errors(func: Callable[P, R]) -> Callable[P, R]:
    """Wrap an MCP tool function so exceptions become sanitized ToolErrors."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            raise to_tool_error(exc) from None

    return wrapper
