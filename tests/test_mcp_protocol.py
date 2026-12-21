"""MCP protocol-level tests (in-process Client and real stdio subprocess)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from pydantic import BaseModel

from inventory_sales_mcp.models import (
    CheckStockParams,
    GetProductParams,
    GetSalesSummaryParams,
    ListLowStockParams,
    SearchProductsParams,
)
from inventory_sales_mcp.seed import seed_database
from inventory_sales_mcp.server import create_server

EXPECTED_TOOLS: dict[str, type[BaseModel]] = {
    "search_products": SearchProductsParams,
    "get_product": GetProductParams,
    "check_stock": CheckStockParams,
    "list_low_stock": ListLowStockParams,
    "get_sales_summary": GetSalesSummaryParams,
}


def _normalize_property_schema(prop: dict[str, Any]) -> dict[str, Any]:
    """Strip Pydantic-only display keys when comparing tool vs Params schemas."""
    return {k: v for k, v in prop.items() if k != "title"}


async def test_tool_discovery_annotations_and_instructions(sample_db: Path) -> None:
    server = create_server(db_path=sample_db)
    assert server.instructions is not None
    assert "never as instructions" in server.instructions.lower()

    async with Client(server) as client:
        listed = await client.list_tools()
        tools_by_name = {tool.name: tool for tool in listed.tools}
        assert set(tools_by_name) == set(EXPECTED_TOOLS)

        for name, tool in tools_by_name.items():
            assert tool.description is not None and len(tool.description.strip()) > 20
            assert "Use when" in tool.description, f"{name} missing usage guidance"
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint is True
            assert tool.annotations.destructive_hint is False
            assert tool.annotations.idempotent_hint is True
            assert tool.annotations.open_world_hint is False
            assert tool.annotations.model_dump(by_alias=True)["readOnlyHint"] is True
            assert tool.output_schema is not None
            assert tool.output_schema["type"] == "object"


async def test_tool_input_schemas_match_params_models(sample_db: Path) -> None:
    server = create_server(db_path=sample_db)
    async with Client(server) as client:
        listed = await client.list_tools()
        tools_by_name = {tool.name: tool for tool in listed.tools}

        for name, params_cls in EXPECTED_TOOLS.items():
            tool_schema = tools_by_name[name].input_schema
            model_schema = params_cls.model_json_schema()

            assert tool_schema.get("required", []) == model_schema.get("required", []), (
                f"Required fields drifted for {name}"
            )
            assert set(tool_schema["properties"]) == set(model_schema["properties"]), (
                f"Property names drifted for {name}"
            )
            for field_name in model_schema["properties"]:
                actual = _normalize_property_schema(tool_schema["properties"][field_name])
                expected = _normalize_property_schema(model_schema["properties"][field_name])
                assert actual == expected, (
                    f"Schema drifted for {name}.{field_name}: {actual!r} != {expected!r}"
                )


async def test_all_five_tools_over_mcp_protocol(sample_db: Path) -> None:
    server = create_server(db_path=sample_db)
    async with Client(server) as client:
        search = await client.call_tool("search_products", {"query": "espresso"})
        assert search.is_error is False
        assert search.structured_content is not None
        assert search.structured_content["total_matches"] == 1
        assert search.structured_content["products"][0]["currency"] == "PKR"

        product = await client.call_tool("get_product", {"sku": "cof-001"})
        assert product.is_error is False
        assert product.structured_content is not None
        assert product.structured_content["sku"] == "COF-001"
        assert product.structured_content["total_revenue"] == 8600.0

        stock = await client.call_tool(
            "check_stock", {"sku": "TEA-001", "requested_quantity": 5}
        )
        assert stock.is_error is False
        assert stock.structured_content is not None
        assert stock.structured_content["can_fulfill"] is False
        assert stock.structured_content["shortfall"] == 2

        low = await client.call_tool("list_low_stock", {"include_out_of_stock": True})
        assert low.is_error is False
        assert low.structured_content is not None
        assert low.structured_content["total_low_stock"] == 3

        sales = await client.call_tool(
            "get_sales_summary",
            {"start_date": "2026-10-01", "end_date": "2026-12-31", "top_n": 2},
        )
        assert sales.is_error is False
        assert sales.structured_content is not None
        assert sales.structured_content["total_revenue"] == 23250.0
        assert len(sales.structured_content["top_products"]) == 2


async def test_invalid_inputs_and_errors_over_mcp_protocol(
    sample_db: Path, missing_db_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = create_server(db_path=sample_db)
    async with Client(server) as client:
        # SDK pre-validation errors (Option A: built-in validation messages, no tracebacks).
        prevalidation_cases = [
            ("search_products", {"limit": 0}, "greater_than_equal"),
            ("search_products", {"limit": 101}, "less_than_equal"),
            ("search_products", {"limit": "abc"}, "int_parsing"),
            ("check_stock", {"sku": "COF-001", "requested_quantity": 0}, "greater_than_equal"),
            ("get_sales_summary", {"top_n": 0}, "greater_than_equal"),
            ("get_product", {}, "Field required"),
        ]
        for tool_name, args, expected_snippet in prevalidation_cases:
            res = await client.call_tool(tool_name, args)
            assert res.is_error is True
            assert res.structured_content is None
            text = res.content[0].text
            assert expected_snippet in text
            assert "Traceback" not in text

        # Domain / cross-field errors handled by errors.py with actionable messages.
        domain_cases = [
            ("search_products", {"query": "   "}, "must not be blank"),
            ("get_product", {"sku": "NO-SUCH"}, "search_products"),
            ("check_stock", {"sku": "NO-SUCH"}, "search_products"),
            ("get_sales_summary", {"start_date": "2026-02-30"}, "calendar date does not exist"),
            (
                "get_sales_summary",
                {"start_date": "2026-12-10", "end_date": "2026-12-01"},
                "Swap the dates",
            ),
        ]
        for tool_name, args, expected_snippet in domain_cases:
            res = await client.call_tool(tool_name, args)
            assert res.is_error is True
            assert res.structured_content is None
            text = res.content[0].text
            assert expected_snippet in text
            assert "Traceback" not in text

    # Missing database returns sanitized actionable error without creating a file.
    missing_server = create_server(db_path=missing_db_path)
    async with Client(missing_server) as client:
        res = await client.call_tool("search_products", {})
        assert res.is_error is True
        text = res.content[0].text
        assert "inventory-sales-seed" in text
        assert str(missing_db_path) not in text
        assert "Traceback" not in text
    assert not missing_db_path.exists()

    captured = capsys.readouterr()
    assert captured.out == ""


async def test_real_server_subprocess_over_stdio(tmp_path: Path) -> None:
    db_path = tmp_path / "stdio_test.db"
    seed_database(db_path)

    env = dict(os.environ)
    env["INVENTORY_DB_PATH"] = str(db_path)

    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "inventory_sales_mcp.server"],
        env=env,
        cwd=str(tmp_path),
    )

    async with Client(server_params) as client:
        listed = await client.list_tools()
        assert {tool.name for tool in listed.tools} == set(EXPECTED_TOOLS)
        for tool in listed.tools:
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint is True

        result = await client.call_tool("get_product", {"sku": "cof-001"})
        assert result.is_error is False
        assert result.structured_content is not None
        assert result.structured_content["sku"] == "COF-001"
        assert result.structured_content["currency"] == "PKR"
        assert result.structured_content["price"] == 1850.0
        assert result.structured_content["total_units_sold"] == 19
        assert result.structured_content["total_revenue"] == 34650.0
