"""Optional local MCP interface. The two tools expose prompts only."""

from typing import Any

from mcp.server.fastmcp import FastMCP

from .catalog import questions, select


def serve():
    app = FastMCP("SEC Filing Checks")

    @app.tool()
    def list_cases(ticker: str | None = None, category: str | None = None) -> list[dict[str, str]]:
        """List question IDs. Filter by ticker or by per_share, treasury or statements."""
        return [
            {k: c[k] for k in ("id", "ticker", "category", "form")}
            for c in select(ticker=ticker, category=category)
        ]

    @app.tool()
    def get_question(case_id: str) -> dict[str, Any]:
        """Read one question with response rules and links to its SEC filing and index."""
        return questions(select(case_id=case_id))

    app.run(transport="stdio")
