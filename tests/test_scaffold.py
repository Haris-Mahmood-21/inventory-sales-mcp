"""Scaffold and MCP Python SDK v2 API verification tests."""

from __future__ import annotations

import importlib.metadata

from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

import inventory_sales_mcp


class _ProbeOutput(BaseModel):
    sku: str
    stock_quantity: int


def _build_probe_server() -> MCPServer:
    server = MCPServer("scaffold-probe")

    @server.tool(
        title="Probe Item",
        annotations=ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    def probe_item(sku: str, count: int = Field(default=1, ge=1)) -> _ProbeOutput:
        """Return a probe output or raise a controlled ToolError."""
        if sku == "MISSING":
            raise ToolError(
                "No product found with SKU 'MISSING'. Call search_products to find valid SKUs."
            )
        return _ProbeOutput(sku=sku, stock_quantity=count)

    return server


def test_package_metadata_and_sdk_version() -> None:
    assert inventory_sales_mcp.__version__ == "0.1.0"
    mcp_version = importlib.metadata.version("mcp")
    major = int(mcp_version.split(".", 1)[0])
    assert major == 2, f"Expected official mcp SDK v2, got {mcp_version}"


async def test_mcp_v2_annotations_and_structured_output() -> None:
    server = _build_probe_server()
    async with Client(server) as client:
        listed = await client.list_tools()
        assert len(listed.tools) == 1
        tool = listed.tools[0]

        assert tool.name == "probe_item"
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert tool.annotations.idempotent_hint is True
        assert tool.annotations.open_world_hint is False
        assert tool.annotations.model_dump(by_alias=True)["readOnlyHint"] is True

        assert tool.output_schema is not None
        assert tool.output_schema["type"] == "object"
        assert set(tool.output_schema["properties"]) == {"sku", "stock_quantity"}

        result = await client.call_tool("probe_item", {"sku": "COF-001", "count": 3})
        assert result.is_error is False
        assert result.structured_content == {"sku": "COF-001", "stock_quantity": 3}


async def test_mcp_v2_tool_error_is_clean_and_actionable() -> None:
    server = _build_probe_server()
    async with Client(server) as client:
        result = await client.call_tool("probe_item", {"sku": "MISSING"})
        assert result.is_error is True
        assert result.structured_content is None
        message = result.content[0].text
        assert "No product found with SKU 'MISSING'" in message
        assert "search_products" in message
        assert "Traceback" not in message


async def test_mcp_v2_sdk_prevalidation_error_behavior() -> None:
    server = _build_probe_server()
    async with Client(server) as client:
        result = await client.call_tool("probe_item", {"sku": "COF-001", "count": 0})
        assert result.is_error is True
        assert result.structured_content is None
        message = result.content[0].text
        assert "greater_than_equal" in message
        assert "Traceback" not in message

        missing = await client.call_tool("probe_item", {})
        assert missing.is_error is True
        assert "Field required" in missing.content[0].text
        assert "Traceback" not in missing.content[0].text

        extra = await client.call_tool("probe_item", {"sku": "COF-001", "unknown": 123})
        assert extra.is_error is False
        assert extra.structured_content == {"sku": "COF-001", "stock_quantity": 1}


async def test_mcp_v2_calls_do_not_write_to_stdout(capsys) -> None:
    server = _build_probe_server()
    async with Client(server) as client:
        await client.call_tool("probe_item", {"sku": "COF-001", "count": 2})
        await client.call_tool("probe_item", {"sku": "MISSING"})
    captured = capsys.readouterr()
    assert captured.out == ""
