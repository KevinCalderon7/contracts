"""Entry point: `uv run python -m server` (stdio transport)."""

from server.app import mcp

if __name__ == "__main__":
    mcp.run("stdio")
