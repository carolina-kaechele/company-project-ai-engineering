"""Prueba el servidor como cliente MCP externo: un flujo por tool y los rechazos.

    uv run python check.py <token> [url]

Crea un ticket de prueba en el gestor y lo deja descartado. No toca el inventario.
"""
import asyncio
import json
import sys

import httpx
from fastmcp import Client

URL = sys.argv[2] if len(sys.argv) > 2 else "http://localhost:8010/mcp"


def show(title: str, value: object) -> None:
    print(f"\n## {title}\n{json.dumps(value, ensure_ascii=False, indent=1, default=str)}")


async def main(token: str) -> None:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    anonymous = httpx.post(URL, json=body, headers={"Accept": "application/json, text/event-stream"})
    show(f"Sin token: HTTP {anonymous.status_code}", anonymous.json())

    async with Client(URL, auth=token) as client:
        async def call(name: str, **arguments):
            result = await client.call_tool(name, arguments, raise_on_error=False)
            value = json.loads(result.content[0].text) if result.is_error else result.structured_content
            show(f"{name} {json.dumps(arguments, ensure_ascii=False)}", value)
            return value

        show("Discovery", {t.name: t.description.split("\n")[0] for t in await client.list_tools()})
        ticket = await call(
            "tickets_create", title="Prueba del servidor MCP", description="Se puede ignorar",
            category="technical_failure", origin="internal", branch="remote",
        )
        await call("tickets_search", ticket_id=ticket["ticket_id"])
        await call("tickets_update_status", ticket_id=ticket["ticket_id"], status="discarded")
        await call("tickets_update_status", ticket_id=ticket["ticket_id"], status="open")
        await call("inventory_query", product="portátil")
        await call("inventory_query", product="portátil", operation="update")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
