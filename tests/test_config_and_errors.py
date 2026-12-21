"""Tests for project configuration, stderr logging, and error handling."""

from __future__ import annotations

import logging
import sqlite3
import sys
from pathlib import Path

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from inventory_sales_mcp.config import (
    CURRENCY_CODE,
    DB_PATH_ENV_VAR,
    DEFAULT_DB_PATH,
    LOGGER_NAME,
    MINOR_UNITS_PER_MAJOR,
    PROJECT_ROOT,
    configure_logging,
    get_db_path,
)
from inventory_sales_mcp.errors import (
    DatabaseNotFoundError,
    DatabaseQueryError,
    InputValidationError,
    InventoryError,
    ProductNotFoundError,
    handle_tool_errors,
    to_tool_error,
)


class _DummyOutput(BaseModel):
    status: str


def test_project_root_and_constants() -> None:
    assert (PROJECT_ROOT / "pyproject.toml").is_file()
    assert DEFAULT_DB_PATH == PROJECT_ROOT / "data" / "inventory.db"
    assert CURRENCY_CODE == "PKR"
    assert MINOR_UNITS_PER_MAJOR == 100


def test_get_db_path_ignores_cwd_by_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(DB_PATH_ENV_VAR, raising=False)
    monkeypatch.chdir(tmp_path)
    assert get_db_path() == DEFAULT_DB_PATH


def test_get_db_path_env_and_explicit_precedence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_db = tmp_path / "env.db"
    arg_db = tmp_path / "arg.db"

    monkeypatch.setenv(DB_PATH_ENV_VAR, f"  {env_db}  ")
    assert get_db_path() == env_db.resolve()

    assert get_db_path(arg_db) == arg_db.resolve()
    assert get_db_path(str(arg_db)) == arg_db.resolve()

    monkeypatch.setenv(DB_PATH_ENV_VAR, "   ")
    assert get_db_path() == DEFAULT_DB_PATH


@pytest.mark.parametrize("blank_path", ["", "   ", "\t\n"])
def test_get_db_path_rejects_blank_explicit_path(blank_path: str) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        get_db_path(blank_path)


def test_configure_logging_writes_only_to_stderr_and_is_idempotent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    logger = logging.getLogger(LOGGER_NAME)
    original_handlers = list(logger.handlers)
    try:
        logger.handlers.clear()
        configured = configure_logging(logging.INFO)
        configured_again = configure_logging(logging.DEBUG)

        assert configured is configured_again
        assert configured.propagate is False
        assert configured.level == logging.DEBUG
        stderr_handlers = [
            h
            for h in configured.handlers
            if isinstance(h, logging.StreamHandler) and h.stream is sys.stderr
        ]
        assert len(stderr_handlers) == 1

        configured.error("diagnostic test message")
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "diagnostic test message" in captured.err
    finally:
        logger.handlers[:] = original_handlers


def test_domain_exceptions_are_actionable_and_hide_internal_paths() -> None:
    val_err = InputValidationError(
        "start_date must be on or before end_date",
        "Swap the dates or omit one bound and retry",
    )
    assert val_err.user_message == (
        "start_date must be on or before end_date. "
        "Swap the dates or omit one bound and retry."
    )

    missing_sku = ProductNotFoundError("COF-999")
    assert "COF-999" in missing_sku.user_message
    assert "search_products" in missing_sku.user_message

    secret_path = "/secret/internal/inventory.db"
    missing_db = DatabaseNotFoundError(secret_path)
    assert secret_path not in missing_db.user_message
    assert "uv run inventory-sales-seed" in missing_db.user_message
    assert missing_db.diagnostic_detail is not None
    assert secret_path in missing_db.diagnostic_detail

    query_err = DatabaseQueryError("no such table: secret_table")
    assert "secret_table" not in query_err.user_message
    assert "uv run inventory-sales-seed --reset" in query_err.user_message


def test_to_tool_error_sanitizes_sqlite_and_unexpected_errors(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(logging.INFO)

    existing = ToolError("Already formatted error.")
    assert to_tool_error(existing) is existing

    base_err = InventoryError("Domain problem. Try another SKU.")
    assert str(to_tool_error(base_err)) == "Domain problem. Try another SKU."

    db_missing = to_tool_error(DatabaseNotFoundError("/private/path/store.db"))
    assert "/private/path/store.db" not in str(db_missing)
    assert "Traceback" not in str(db_missing)

    sqlite_err = to_tool_error(sqlite3.OperationalError("no such table: products"))
    assert "no such table" not in str(sqlite_err)
    assert "Unable to read the inventory database" in str(sqlite_err)
    assert "Traceback" not in str(sqlite_err)

    unexpected = to_tool_error(RuntimeError("internal boom"))
    assert "internal boom" not in str(unexpected)
    assert "An unexpected error occurred" in str(unexpected)
    assert "Traceback" not in str(unexpected)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "/private/path/store.db" in captured.err
    assert "no such table: products" in captured.err
    assert "internal boom" in captured.err


async def test_handle_tool_errors_preserves_schema_and_sanitizes_mcp_responses(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(logging.INFO)
    server = MCPServer("errors-integration-test")

    @server.tool(
        title="Trigger Case",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    @handle_tool_errors
    def trigger_case(mode: str) -> _DummyOutput:
        """Exercise success and error paths through MCPServer."""
        if mode == "not_found":
            raise ProductNotFoundError("TEA-404")
        if mode == "missing_db":
            raise DatabaseNotFoundError(Path("/secret/internal/db.sqlite"))
        if mode == "sqlite":
            raise sqlite3.OperationalError("no such table: products")
        if mode == "boom":
            raise RuntimeError("boom")
        return _DummyOutput(status="ok")

    async with Client(server) as client:
        listed = await client.list_tools()
        assert len(listed.tools) == 1
        tool = listed.tools[0]
        assert tool.input_schema["required"] == ["mode"]
        assert tool.input_schema["properties"]["mode"]["type"] == "string"
        assert tool.output_schema is not None
        assert "status" in tool.output_schema["properties"]

        ok = await client.call_tool("trigger_case", {"mode": "ok"})
        assert ok.is_error is False
        assert ok.structured_content == {"status": "ok"}

        cases = [
            ("not_found", "TEA-404", "search_products"),
            ("missing_db", "not initialized", "inventory-sales-seed"),
            ("sqlite", "Unable to read the inventory database", "inventory-sales-seed"),
            ("boom", "An unexpected error occurred", "Verify your inputs"),
        ]
        for mode, expected_a, expected_b in cases:
            res = await client.call_tool("trigger_case", {"mode": mode})
            assert res.is_error is True
            assert res.structured_content is None
            text = res.content[0].text
            assert expected_a in text
            assert expected_b in text
            assert "Traceback" not in text
            assert "/secret/internal/db.sqlite" not in text
            assert "no such table" not in text
            assert "boom" not in text

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "/secret/internal/db.sqlite" in captured.err
