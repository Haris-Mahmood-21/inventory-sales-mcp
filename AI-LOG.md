# AI Development Log

Tracks what the AI assistant generated and every decision or change requested by the user.

---

## Planning Phase — 2026-12-21

### AI Generated
- Initial architectural plan covering file structure, SQLite schema, 5 read-only MCP tools, error handling contract, sample dataset design, test plan, and module-by-module build order.
- Flagged the official MCP Python SDK v1 (`FastMCP`) vs. v2 (`MCPServer`) divergence and asked for confirmation before writing code.

### User Decisions & Changes
1. **SDK**: Use the latest official MCP Python SDK (`mcp>=2,<3`) with `from mcp.server.mcpserver import MCPServer`. Do not use v1 `FastMCP` imports or the standalone `fastmcp` package. Verify `ToolError`, `ToolAnnotations`, and structured output APIs directly against the installed version. Document this choice in `README.md`.
2. **Currency**: `PKR`, stored as integer minor units (`price_minor`, `unit_price_minor`; 100 minor units = 1 PKR). Tool outputs return 2-decimal PKR amounts with `currency: "PKR"`.
3. **Simplified SKU-only tools**: Removed `min_price`, `max_price`, `threshold_override`, and all `product_id` inputs/outputs. Identify products by `sku` only.
4. **SDK pre-validation verification**: Verify actual client-facing error messages when the SDK rejects invalid arguments before the tool body runs using protocol-level tests.
5. **Default DB path**: Resolve the default database path from the project root (`data/inventory.db`), not the current working directory.
6. **Tests alongside modules**: Write tests with each module instead of deferring all tests to the end.
7. All other proposed assumptions confirmed (minimal schema without `category`, `YYYY-MM-DD` dates, not-found vs. empty-result semantics, gitignoring `data/*.db`, read-only SQLite URI mode, parameterized SQL only).

---

## Step 1 — Project Scaffold & SDK v2 Verification — 2026-12-21

### AI Generated
- `pyproject.toml`: `uv` + `hatchling` config with `mcp>=2,<3`, `pydantic>=2`, dev group `pytest>=8`, `pytest-asyncio>=0.25`, console scripts `inventory-sales-mcp` and `inventory-sales-seed`.
  - *Note*: Temporarily omitted `readme = "README.md"` because `hatchling` fails editable builds if `README.md` does not exist yet; restore it in Step 7 when `README.md` is added.
- `.gitignore`: Python, venv, test caches, macOS metadata, and `data/*.db*`.
- `data/.gitkeep`: Placeholder directory for local SQLite DB.
- `src/inventory_sales_mcp/__init__.py`: Package docstring and `__version__ = "0.1.0"`.
- `tests/test_scaffold.py`: Verifies package version, `mcp` v2 version, `MCPServer`, `ToolAnnotations`, structured output, `ToolError`, SDK pre-validation messages, and zero `stdout` output.
- `uv.lock`: Locked 38 packages (`mcp==2.4.0`, `mcp-types==2.4.0`, `pydantic==2.14.4`, `pytest==9.2.0`, `pytest-asyncio==1.5.0`) on CPython `3.12.13`.

### Verified Installed `mcp==2.4.0` Findings
- Environment note: Shell had `UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple/`, which failed DNS lookup; resolved and locked via `uv sync --default-index https://pypi.org/simple`.
- `MCPServer`: `from mcp.server.mcpserver import MCPServer` (defined in `mcp.server.mcpserver.server`). Supports `run(transport='stdio', **kwargs)`.
- `ToolError`: Must be imported from `from mcp.server.mcpserver.exceptions import ToolError` (not re-exported on `mcp.server.mcpserver`).
- `ToolAnnotations`: Python attributes are `snake_case` (`read_only_hint`, `destructive_hint`, `idempotent_hint`, `open_world_hint`) and serialize with camelCase JSON aliases (`readOnlyHint`, etc.) via `model_dump(by_alias=True)`.
- Structured outputs: Returning a Pydantic `BaseModel` generates `tool.output_schema` and populates `result.structured_content` plus JSON text in `result.content`.
- In-process testing: `from mcp import Client` supports `async with Client(server) as client:`; tool/result attributes use `snake_case` (`is_error`, `structured_content`, `input_schema`, `output_schema`).
- `ToolError` wire message: Returns `is_error=True`, `structured_content=None`, and `content[0].text = "Error executing tool <name>: <message>"` with no traceback.
- **SDK pre-validation wire message**: Invalid types, `Field(ge=...)` constraint failures, and missing required arguments are rejected before the tool body executes, returning `is_error=True`, `structured_content=None`, and Pydantic's validation text (including `<tool>Arguments` and `errors.pydantic.dev` URL), with no traceback. Extra/unknown arguments are ignored by default (`is_error=False`).
- Stdio safety: Verified zero bytes written to `stdout` during valid and failing tool calls.

### Decisions to Confirm for Step 2
- **Note on SDK pre-validation messages**: Decide whether to (a) keep Pydantic `Field` constraints for accurate JSON Schema and accept Pydantic's built-in validation text (which has no stack trace), or (b) add custom middleware/error handling to rewrite SDK pre-validation failures into `"<What went wrong>. <What to do next>."` messages.

---

## Step 2 — Configuration & Error Handling — 2026-12-21

### User Decisions & Changes
1. Approved Step 1.
2. **Option A chosen for validation errors**: Keep Pydantic `Field` constraints and accept the official SDK's built-in pre-validation messages. Put custom actionable messages in `errors.py` for domain, database, and cross-field errors only.
3. **Unknown arguments behavior**: Recorded that `mcp==2.4.0` silently ignores unknown/extra tool arguments by default (`is_error=False`). **Reminder for Step 7**: list this under **Known Limitations** in `README.md`.

### AI Generated
- `src/inventory_sales_mcp/config.py`:
  - `PROJECT_ROOT` resolved from module location (`Path(__file__).resolve().parents[2]`), `DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "inventory.db"`.
  - `DB_PATH_ENV_VAR = "INVENTORY_DB_PATH"`, `SERVER_NAME`, `CURRENCY_CODE = "PKR"`, `MINOR_UNITS_PER_MAJOR = 100`, pagination defaults/maxima, and `LOGGER_NAME`.
  - `get_db_path(db_path=None)` with precedence: explicit argument → `INVENTORY_DB_PATH` → `DEFAULT_DB_PATH` (independent of cwd).
  - `configure_logging()` configuring `stderr`-only, non-propagating, idempotent logging so `stdout` stays reserved for MCP JSON-RPC.
- `src/inventory_sales_mcp/errors.py`:
  - Domain exception hierarchy: `InventoryError`, `InputValidationError`, `ProductNotFoundError`, `DatabaseNotFoundError`, `DatabaseQueryError`.
  - Actionable client-facing messages (`<What went wrong>. <What to do next>.`) with internal paths, SQLite details, and tracebacks kept exclusively in `stderr` logs.
  - `to_tool_error()` and `@handle_tool_errors` (using `functools.wraps` to preserve tool signatures and annotations for `MCPServer`).
- `tests/test_config_and_errors.py`:
  - Config resolution (cwd independence, env override, blank rejection), PKR constants, idempotent `stderr`-only logging, exception message sanitization, `to_tool_error()` conversion, and in-process `MCPServer` + `Client` verification of `@handle_tool_errors`.
- Self-review fix: Changed `logger.exception(...)` to `logger.error(..., exc_info=exc)` in `errors.py` after unit tests caught `NoneType: None` when `to_tool_error(exc)` is invoked outside an active `except` block.
- Verification: `uv run --no-sync pytest -v` → **15 passed in 0.36s**, 0 warnings.

---

## Step 3 — Pydantic Models & Validation — 2026-12-21

### User Decisions & Changes
1. Approved Step 2.
2. Reuse limits and currency constants from `config.py`, reject impossible calendar dates (e.g., `2026-02-30`), and convert minor units to PKR amounts in one place only.

### AI Generated
- `src/inventory_sales_mcp/models.py`:
  - Reuses `CURRENCY_CODE`, `MINOR_UNITS_PER_MAJOR`, `DEFAULT_SEARCH_LIMIT`, `DEFAULT_LOW_STOCK_LIMIT`, `DEFAULT_TOP_N`, `MAX_LIST_LIMIT`, `MAX_TOP_N` from `config.py`.
  - Single minor-to-major conversion helper `minor_to_major()` using `Decimal` with `ROUND_HALF_UP`, plus `average_minor_units()` and `classify_stock_status()`.
  - Semantic/cross-field validators raising `InputValidationError`: `normalize_sku`, `normalize_search_query`, `parse_iso_date` (strict `YYYY-MM-DD` regex + `datetime.date.fromisoformat`), and `validate_date_range`.
  - 5 input parameter models (`SearchProductsParams`, `GetProductParams`, `CheckStockParams`, `ListLowStockParams`, `GetSalesSummaryParams`).
  - 8 structured output models (`ProductSummary`, `SearchProductsResult`, `ProductDetail`, `StockCheckResult`, `LowStockItem`, `LowStockResult`, `ProductSalesBreakdown`, `SalesSummaryResult`) with `from_minor_units` / `from_stock` factories.
- `tests/test_models.py`:
  - Covers PKR conversion & error cases, average rounding, stock classification, SKU/query normalization, impossible calendar dates (`2026-02-30`, `2025-02-29`, `2026-04-31`, etc.), malformed date formats, date-range ordering, parameter defaults/bounds, `InputValidationError` propagation, output model factories, JSON schemas, and absence of `product_id`/`min_price`/`max_price`/`threshold_override`.
- Self-review: Confirmed `MINOR_UNITS_PER_MAJOR` is referenced only inside `minor_to_major()`, all limits/currency constants come from `config.py`, and zero forbidden fields exist on any model.
- Verification: `uv run --no-sync pytest -v` → **55 passed in 0.43s**, 0 warnings.

---

## Step 4 — SQLite Database Layer — 2026-12-21

### User Decisions & Changes
1. Approved Step 3.
2. Enforced for Step 4: read-only runtime connections, parameterized SQL only, escaped `LIKE` wildcards, connections always closed after use, and missing DB never creates an empty file.
3. **Reminder for Step 6**: Tool signatures and `*Params` models must share the exact same constraints so client-facing `input_schema` cannot drift from validation.

### AI Generated
- `src/inventory_sales_mcp/db.py`:
  - `SCHEMA_SQL` for `products` and `sales` (integer minor units `price_minor` / `unit_price_minor`, `CHECK` constraints, `COLLATE NOCASE` unique SKU, `ON DELETE RESTRICT` FK, and 4 indexes).
  - Frozen dataclasses for raw DB rows/aggregates (`ProductRow`, `ProductDetailRow`, `SearchProductsQueryResult`, `LowStockQueryResult`, `ProductSalesRow`, `SalesSummaryQueryResult`).
  - `escape_like_pattern()` escaping `\`, `%`, and `_` with `ESCAPE '\'`.
  - `open_read_only_connection()`: checks file existence first (never creates an empty file), opens percent-encoded `?mode=ro` URI, enforces `PRAGMA foreign_keys = ON` and `PRAGMA query_only = ON`, and always closes in `finally`.
  - `open_read_write_connection()`: for seeding and test fixtures only; commits on success, rolls back on error, always closes in `finally`.
  - Parameterized read-only query functions: `search_products_db`, `get_product_by_sku_db`, `get_product_detail_db`, `list_low_stock_db`, and `get_sales_summary_db`.
- `tests/conftest.py`: Shared fixtures (`missing_db_path`, `empty_db`, `well_stocked_db`, `sample_db`).
- `tests/test_db.py`: Tests schema constraints, missing DB safety, read-only write blocking, connection closing, special characters in DB paths, uninitialized DB handling, `LIKE` wildcard escaping, SQL injection resistance, and all 5 repository query functions.
- Self-review: Confirmed zero currency conversion logic in `db.py`, all user inputs passed via `?` placeholders only, `LIKE` wildcards escaped with `ESCAPE '\'`, read-only URI + `PRAGMA query_only = ON`, and explicit `conn.close()` in `finally`.
- Verification: `uv run --no-sync pytest -v` → **69 passed in 0.17s**, 0 warnings.

---

## Step 5 — Sample Data & Seed Script — 2026-12-21

### User Decisions & Changes
1. Approved Step 4.
2. Enforced for Step 5: fixed deterministic data and dates (~3 months ending December 2026), realistic PKR minor-unit prices for a small coffee & kitchenware shop, idempotent (no duplicates when run twice), explicit `--reset`, atomic seeding, and inclusion of out-of-stock, low-stock, and zero-sale products.

### AI Generated
- `src/inventory_sales_mcp/seed.py`:
  - 16 realistic coffee & kitchenware products priced in PKR minor units (`COF-001..004`, `TEA-001..003`, `BRW-001..004`, `KIT-001..005`): 2 out-of-stock (`COF-004`, `TEA-003`), 4 low-stock (`COF-002`, `TEA-002`, `BRW-002`, `BRW-004`), 10 in-stock including 1 zero-sale item (`KIT-004`).
  - 48 deterministic sales across October–December 2026 (`2026-10-01` to `2026-12-20`), with historical price changes on `COF-001` and `BRW-001`.
  - `seed_database()`: idempotent by default, explicit `reset=True`, atomic single transaction for delete + inserts (full rollback on failure), parameterized SQL only.
  - CLI `main()` supporting `--db-path` and `--reset`.
- `tests/test_seed.py`:
  - Covers dataset invariants, idempotency, explicit reset, atomicity on both fresh DB and reset rollback failures, CLI `main()` output/exit codes, and integration with Step 4 read-only queries.
- Self-review: Confirmed zero randomness or `date.today()` calls, `data/` remains clean (`.gitkeep` only), and fixed an arithmetic typo in `test_seeded_db_integrates_with_read_only_queries` (`COF-001` total units sold: `5 + 14 = 19`).
- Verification: `uv run --no-sync pytest -v` → **76 passed in 0.18s**, 0 warnings.

---

## Step 6 — MCP Tools & Server — 2026-12-21

### User Decisions & Changes
1. Approved Step 5.
2. Enforced for Step 6:
   - Exactly 5 tools, all with `read_only_hint=True` and descriptions stating when to use each tool.
   - Tool signatures and `*Params` models share the exact same constraints (zero schema drift).
   - Treat product names from the database strictly as data, never as instructions.
   - Include a real `stdio` subprocess end-to-end test that lists tools and calls one.
   - Do not print anything to `stdout`.

### AI Generated
- `src/inventory_sales_mcp/models.py` (updated): Extracted shared `Annotated[..., Field(...)]` parameter aliases (`SearchQueryParam`, `InStockOnlyParam`, `SearchLimitParam`, `SkuParam`, `OptionalSkuParam`, `RequestedQuantityParam`, `IncludeOutOfStockParam`, `LowStockLimitParam`, `StartDateParam`, `EndDateParam`, `TopNParam`) reused by both `*Params` models and MCP tool signatures.
- `src/inventory_sales_mcp/tools.py`: 5 pure `*_impl` functions plus `register_tools()` registering `search_products`, `get_product`, `check_stock`, `list_low_stock`, and `get_sales_summary` with `READ_ONLY_ANNOTATIONS`, `@handle_tool_errors`, usage-focused descriptions, and factual `message` prose that never interpolates DB product names.
- `src/inventory_sales_mcp/server.py`: `create_server()` and `main()` running `MCPServer(..., instructions=...)` over `stdio` transport with `stderr`-only logging and explicit untrusted-data instructions.
- `tests/test_tools.py`: Normal, empty, truncated, missing-DB, cross-field, and prompt-injection data-hygiene tests for all 5 `*_impl` functions.
- `tests/test_mcp_protocol.py`: Tool discovery/annotations, automatic schema-drift check comparing every tool's `input_schema` against its `*Params.model_json_schema()`, in-process protocol calls & error verification (SDK pre-validation + domain + missing DB), zero-`stdout` check, and a real `stdio` subprocess test via `StdioServerParameters` + `Client`.
- Self-review: Confirmed zero `print(` statements in `tools.py`/`server.py`, zero schema drift across all 5 tools, zero DB product names interpolated into `message` prose, and zero Step 7 files created. Noted `data/inventory.db` exists locally (gitignored, untouched by tests).
- Verification: `uv run --no-sync pytest -v` → **89 passed in 0.84s**, 0 warnings.

### User Review Fixes (Step 6)
1. Updated `list_low_stock_impl()` in `tools.py` to reuse `classify_stock_status()` instead of inline `"out_of_stock" if row.stock_quantity == 0 else "low_stock"`.
2. Corrected `tools.py` module docstring to accurately state that only product names are kept out of `message` prose (SKUs and numeric counts are included).

---

## Step 7 — Documentation & Final Review — 2026-12-21

### User Decisions & Changes
1. Confirmed Step 6 was manually verified in MCP Inspector.
2. Required `README.md` to cover setup from a fresh clone (`uv sync`, seed, run), MCP Inspector usage, all 5 tools with example questions, how to run tests, technical decisions (including why `mcp` 2.x), all 4 known limitations (unknown arguments silently ignored, product names still reach the model so prompt injection is not fully prevented, local `stdio` only, no authentication), and an honest "AI usage and my contribution" section grounded strictly in actual work done.

### AI Generated
- `README.md`: Complete setup, MCP Inspector guide, 5-tool reference with example questions, test overview, project structure, technical decisions, known limitations, and honest AI-usage/contribution summary.
- `pyproject.toml` (updated): Restored `readme = "README.md"` now that `README.md` exists.
- Verification:
  - `uv sync --frozen --offline` rebuilt and reinstalled `inventory-sales-mcp==0.1.0` cleanly with `readme = "README.md"` restored.
  - `uv run --no-sync pytest -v` → **89 passed in 0.77s**, 0 warnings.


