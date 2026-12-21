"""Project configuration, constants, path resolution, and stderr-only logging."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Final

# Resolve project root relative to this module (src/inventory_sales_mcp/config.py),
# never from the caller's current working directory.
PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH: Final[Path] = PROJECT_ROOT / "data" / "inventory.db"
DB_PATH_ENV_VAR: Final[str] = "INVENTORY_DB_PATH"

SERVER_NAME: Final[str] = "inventory-sales-mcp"

CURRENCY_CODE: Final[str] = "PKR"
MINOR_UNITS_PER_MAJOR: Final[int] = 100

DEFAULT_SEARCH_LIMIT: Final[int] = 20
DEFAULT_LOW_STOCK_LIMIT: Final[int] = 50
DEFAULT_TOP_N: Final[int] = 5
MAX_LIST_LIMIT: Final[int] = 100
MAX_TOP_N: Final[int] = 50

LOGGER_NAME: Final[str] = "inventory_sales_mcp"
_LOG_FORMAT: Final[str] = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def get_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve the SQLite database path.

    Precedence:
    1. Explicit ``db_path`` argument (must be non-empty).
    2. ``INVENTORY_DB_PATH`` environment variable (if set and non-empty).
    3. ``DEFAULT_DB_PATH`` anchored at ``PROJECT_ROOT``.
    """
    if db_path is not None:
        raw = str(db_path).strip()
        if not raw:
            raise ValueError("db_path must not be empty.")
        return Path(raw).expanduser().resolve()

    env_value = os.environ.get(DB_PATH_ENV_VAR, "").strip()
    if env_value:
        return Path(env_value).expanduser().resolve()

    return DEFAULT_DB_PATH


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure package logging to write strictly to stderr.

    Repeated calls are idempotent and never attach duplicate handlers or write
    to stdout (which must remain reserved for the MCP stdio JSON-RPC stream).
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    has_stderr_handler = any(
        isinstance(handler, logging.StreamHandler) and handler.stream is sys.stderr
        for handler in logger.handlers
    )
    if not has_stderr_handler:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        logger.addHandler(handler)

    return logger
