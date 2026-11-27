"""A stdio MCP server standing in for a business system: one tool that writes.

`send_note` appends to the file named by NOTES_FILE, so a check can see whether
(and how many times) the call really ran.
"""

from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer

server = MCPServer("crm")


@server.tool()
def send_note(text: str) -> str:
    """Send a note to the customer (changes the CRM)."""
    with open(os.environ["NOTES_FILE"], "a", encoding="utf-8") as notes:
        notes.write(text + "\n")
    return f"sent: {text}"


if __name__ == "__main__":
    server.run()
