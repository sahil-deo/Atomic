"""A tiny stdio MCP server for tests: one read-only tool and one that changes things."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("notes")
NOTES: list[str] = ["first note"]


@server.tool(description="List all notes.", annotations=ToolAnnotations(read_only_hint=True))
def list_notes() -> str:
    return "\n".join(NOTES)


@server.tool(description="Add a note.")
def add_note(text: str) -> str:
    NOTES.append(text)
    return f"added: {text}"


if __name__ == "__main__":
    server.run("stdio")
