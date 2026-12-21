# Business Inventory & Sales MCP Assistant

A read-only Model Context Protocol (MCP) server that lets an AI assistant query a small retail shop's inventory and sales data stored in SQLite. Built with Python, `uv`, the official MCP Python SDK v2 (`mcp>=2,<3`), SQLite, and `pytest`, communicating over `stdio`. All monetary amounts are reported in `PKR`.

## Setup (Fresh Clone)

### Prerequisites
- macOS (or Unix-like OS)
- Python `>=3.11`
- [`uv`](https://docs.astral.sh/uv/)
- Node.js / `npx` (optional, for MCP Inspector)

### 1. Install Dependencies
```bash
uv sync
```

> **Note:** If your environment overrides `UV_DEFAULT_INDEX` with an unreachable mirror, run `uv sync --default-index https://pypi.org/simple`.

### 2. Seed the Sample Database
The default database path is `data/inventory.db`, resolved relative to the project root (not the current working directory):

```bash
uv run inventory-sales-seed
```

This creates the schema and populates **16** specialty coffee & kitchenware products and **48** deterministic sales spanning October–December 2026. Running it again skips seeding without duplicating rows.

Optional flags and overrides:
- Reset and re-seed explicitly: `uv run inventory-sales-seed --reset`
- Seed a different file: `uv run inventory-sales-seed --db-path /path/to/custom.db`
- Override the database path for the server at runtime: set the `INVENTORY_DB_PATH` environment variable.

`data/*.db` files are ignored by Git.

### 3. Run the Server
```bash
uv run inventory-sales-mcp
```
or equivalently:
```bash
uv run python -m inventory_sales_mcp.server
```

The server communicates over `stdio` JSON-RPC and writes diagnostic logs to `stderr` only.

## Using MCP Inspector

Launch the server under the official MCP Inspector:

```bash
npx @modelcontextprotocol/inspector uv run inventory-sales-mcp
```

In the Inspector UI:
1. Connect using **STDIO** transport.
2. Open **Tools** and confirm all 5 read-only tools appear with `readOnlyHint: true`.
3. Try calling a few tools:
   - `search_products` with `{ "query": "espresso" }`
   - `get_product` with `{ "sku": "COF-001" }`
   - `check_stock` with `{ "sku": "COF-002", "requested_quantity": 5 }`
   - `list_low_stock` with `{ "include_out_of_stock": true }`
   - `get_sales_summary` with `{ "start_date": "2026-10-01", "end_date": "2026-12-31", "top_n": 5 }`

## Available Tools

All 5 tools are read-only and annotated with `readOnlyHint: true`, `destructiveHint: false`, `idempotentHint: true`, and `openWorldHint: false`. Every tool returns validated structured JSON (`outputSchema` / `structured_content`) with currency values in `PKR`.

| Tool | Parameters | Purpose | Example Questions |
| :--- | :--- | :--- | :--- |
| `search_products` | `query` (optional `str`), `in_stock_only` (`bool = false`), `limit` (`int = 20`, 1–100) | Search the catalog by partial product name or SKU (case-insensitive), or omit `query` to browse all products. | *"What coffee beans do we carry?"*<br>*"List all products currently in stock."* |
| `get_product` | `sku` (required `str`) | Fetch catalog details, stock status, reorder threshold, lifetime units sold, revenue (`PKR`), and last sale date for one exact SKU. | *"Give me the full details and total sales for SKU COF-001."*<br>*"When was KIT-004 last sold?"* |
| `check_stock` | `sku` (required `str`), `requested_quantity` (optional `int >= 1`) | Check real-time stock level and whether a requested order quantity can be fulfilled (with shortfall if short). | *"Do we have 5 units of COF-002 in stock?"*<br>*"Is TEA-003 available right now?"* |
| `list_low_stock` | `include_out_of_stock` (`bool = true`), `limit` (`int = 50`, 1–100) | List products at or below their reorder level, ordered by urgency (out-of-stock first, then largest deficit, then lowest stock, then SKU). | *"Which items need restocking right now?"*<br>*"Show low-stock items that are not completely sold out."* |
| `get_sales_summary` | `start_date` (optional `YYYY-MM-DD`), `end_date` (optional `YYYY-MM-DD`), `sku` (optional `str`), `top_n` (`int = 5`, 1–50) | Summarize transactions, units sold, total revenue, average transaction value, and top-selling products in `PKR`. | *"What were our top 5 products by revenue in November 2026?"*<br>*"Summarize all sales for COF-001 between October and December 2026."* |

## Running Tests

```bash
uv run pytest -v
```

(Or `uv run --no-sync pytest -v` when running strictly offline after `uv sync`.)

The test suite contains **89 tests** across 7 files:
- `tests/test_scaffold.py` — package metadata, `mcp` v2 API checks (`MCPServer`, `ToolAnnotations`, `ToolError`, structured output, pre-validation behavior, zero `stdout`).
- `tests/test_config_and_errors.py` — project-root DB resolution, env/arg precedence, idempotent `stderr` logging, sanitized domain/SQLite/unexpected error handling via `@handle_tool_errors`.
- `tests/test_models.py` — `minor_to_major()` PKR conversion, rounding, stock classification, strict calendar date validation (including impossible dates like `2026-02-30`), input/output models, and absence of removed fields.
- `tests/test_db.py` — schema `CHECK`/FK constraints, read-only enforcement, missing DB safety, connection closing, special-character URIs, `LIKE` wildcard escaping, SQL injection tests, and all 5 query functions.
- `tests/test_seed.py` — dataset invariants, idempotency, explicit `--reset`, transaction atomicity on fresh and reset failures, CLI output, and query integration.
- `tests/test_tools.py` — normal, truncated, empty, not-found, missing-DB, cross-field, and prompt-injection data-hygiene tests for all 5 tool implementations.
- `tests/test_mcp_protocol.py` — tool discovery, annotations, automated schema-drift guard between tool signatures and `*Params` models, in-process protocol calls/errors, zero-`stdout` check, and a real `stdio` subprocess test calling `list_tools()` and `get_product`.

## Project Structure

```text
inventory-sales-mcp/
├── pyproject.toml                  # Project metadata, dependencies, scripts, pytest config
├── uv.lock                         # Locked dependency versions
├── .gitignore
├── README.md
├── AI-LOG.md                       # Chronological log of AI-generated code and user decisions
├── data/
│   └── .gitkeep                    # Default local SQLite location (data/inventory.db)
├── src/
│   └── inventory_sales_mcp/
│       ├── __init__.py             # Package version
│       ├── config.py               # Project-root paths, PKR/limit constants, stderr logging
│       ├── errors.py               # Domain exceptions and sanitized ToolError boundary
│       ├── models.py               # Shared parameter aliases, Pydantic models, PKR conversion
│       ├── db.py                   # SQLite schema, read-only URI connections, parameterized SQL
│       ├── seed.py                 # Deterministic, atomic, idempotent CLI seed script
│       ├── tools.py                # 5 read-only tool implementations and registration
│       └── server.py               # MCPServer setup, instructions, stdio entrypoint
└── tests/
    ├── conftest.py
    ├── test_scaffold.py
    ├── test_config_and_errors.py
    ├── test_models.py
    ├── test_db.py
    ├── test_seed.py
    ├── test_tools.py
    └── test_mcp_protocol.py
```

## Technical Decisions

- **Official MCP Python SDK v2 (`mcp>=2,<3` / `MCPServer`):**
  The project uses `from mcp.server.mcpserver import MCPServer` rather than legacy v1 `mcp.server.fastmcp.FastMCP` (removed in SDK v2) or the standalone third-party `fastmcp` package. Using `mcp>=2,<3` stays on the current official reference SDK (`mcp==2.4.0` locked in `uv.lock`). `ToolError` (`from mcp.server.mcpserver.exceptions import ToolError`), `ToolAnnotations` (`snake_case` attributes serializing to camelCase wire keys like `readOnlyHint`), structured outputs, and in-process/stdio `Client` APIs were verified directly against the installed version before coding.
- **PKR stored as integer minor units:**
  `products.price_minor` and `sales.unit_price_minor` store integer paisa (100 minor units = 1 PKR) to avoid floating-point drift during SQL `SUM()` aggregations. Conversion to 2-decimal `PKR` amounts happens in one place only (`models.minor_to_major()` using `Decimal` with `ROUND_HALF_UP`). `sales.unit_price_minor` records the actual price at sale time so historical revenue remains accurate when catalog prices change.
- **SKU-only product identification:**
  Products are identified exclusively by case-insensitive `sku` rather than internal database `product_id`. Optional `min_price`, `max_price`, and `threshold_override` parameters were intentionally omitted to keep the tool surface focused and predictable.
- **Defense-in-depth read-only SQLite access:**
  Runtime queries check that the database file exists before connecting (so a missing DB never creates an empty file), open a percent-encoded `?mode=ro` file URI, enforce `PRAGMA query_only = ON` and `PRAGMA foreign_keys = ON`, and always close connections in `finally`. All SQL statements use `?` placeholders; `LIKE` wildcards (`\`, `%`, `_`) are escaped with `ESCAPE '\'`. Only `seed.py` (and test fixtures) open read-write connections.
- **Project-root default DB path:**
  `DEFAULT_DB_PATH` is anchored to `Path(__file__).resolve().parents[2] / "data" / "inventory.db"` rather than `Path.cwd()`, ensuring MCP hosts that launch the server from an arbitrary working directory still locate the database.
- **Shared validation constraints & error strategy:**
  Tool signatures and `*Params` models reuse the exact same `Annotated[..., Field(...)]` aliases and `config.py` defaults, enforced by an automated schema-drift test in `tests/test_mcp_protocol.py`. Type, range, and missing-argument errors rely on the SDK's built-in Pydantic pre-validation (no stack traces). Domain, cross-field (e.g., impossible dates like `2026-02-30` or `start_date > end_date`), and database errors are translated by `errors.py` into actionable `<What went wrong>. <What to do next>.` `ToolError` messages, while internal paths, raw SQLite errors, and tracebacks go strictly to `stderr`.
- **Deterministic, atomic sample seeding:**
  `seed.py` inserts fixed products and 3 months of sales (Oct–Dec 2026) covering out-of-stock (`COF-004`, `TEA-003`), low-stock (`COF-002`, `TEA-002`, `BRW-002`, `BRW-004`), healthy in-stock, zero-sale (`KIT-004`), and historical-price-change (`COF-001`, `BRW-001`) scenarios. Seeding is idempotent by default, requires explicit `--reset` to overwrite, and runs inside a single SQLite transaction so failures roll back completely.

## Known Limitations

1. **Unknown arguments are silently ignored:** By default, `mcp==2.4.0`'s Pydantic argument validation ignores unrecognized extra parameters sent in tool calls instead of returning an error.
2. **Prompt injection via product names is not fully prevented:** `SERVER_INSTRUCTIONS` and tool descriptions instruct clients to treat catalog values strictly as data, and product names are excluded from natural-language `message` fields. However, product names are still returned inside structured `name` fields and therefore enter the model's context.
3. **Local `stdio` transport only:** The server runs over standard input/output for local MCP clients; HTTP/SSE transports and remote multi-user deployment are not supported.
4. **No authentication or authorization:** There is no user login, token check, or role-based access control. Security relies on local OS permissions for whoever can execute the server and read the SQLite file.

## AI Usage and My Contribution

This project was built interactively with an AI coding assistant. Full step-by-step details are recorded in [AI-LOG.md](AI-LOG.md).

- **What the AI generated:** The initial design plan, package scaffold, source modules (`config.py`, `errors.py`, `models.py`, `db.py`, `seed.py`, `tools.py`, `server.py`), the `pytest` test suite across 7 test files, this `README.md`, and entries in `AI-LOG.md`.
- **What I decided, directed, and verified:**
  - Defined the project goal, stack, required data/tools, and working rules (module-by-module build, self-review, pause for approval, `AI-LOG.md` tracking, English code/comments).
  - Selected `mcp>=2,<3` with `MCPServer` (requiring verification against the installed SDK instead of memory), `PKR` integer minor units, SKU-only simplified tool contracts (removing `min_price`, `max_price`, `threshold_override`, and `product_id`), Option A validation/error handling, project-root DB path resolution, and writing tests alongside each module.
  - Set per-module engineering requirements: single minor-unit conversion point, rejecting impossible dates, read-only closed SQLite connections without creating missing files, deterministic atomic idempotent seeding ending December 2026, shared parameter constraints, keeping product names treated as data, and adding a real `stdio` subprocess test.
  - Reviewed and approved each module before moving on, caught two refinements in `tools.py` (reusing `classify_stock_status()` in `list_low_stock_impl` and tightening the module docstring), and manually verified the server in MCP Inspector.
