"""Actual remote protocol smoke test against a running server."""
import asyncio
import os
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

async def main():
    base = os.getenv("BASE_URL", "http://127.0.0.1:8765").rstrip("/")
    async with httpx.AsyncClient(trust_env=False) as h:
        r = await h.post(base+"/api/eval/token", json={"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":300})
        r.raise_for_status()
        token = r.json()["token"]
        bad = await h.post(base+"/mcp",json={"jsonrpc":"2.0","id":1,"method":"initialize","params":{}},headers={"Accept":"application/json, text/event-stream"})
        assert bad.status_code == 401
        print("Unauthenticated: rejected (401)")
    async with httpx.AsyncClient(headers={"Authorization":"Bearer "+token},timeout=30,trust_env=False) as h:
        async with streamable_http_client(base+"/mcp",http_client=h) as (read,write,_):
            async with ClientSession(read,write) as s:
                await s.initialize()
                tools = await s.list_tools()
                assert len(tools.tools) == 8 and all(t.outputSchema for t in tools.tools)
                print("Eight MCP tools with input and output schemas:", [t.name for t in tools.tools])
                result = await s.call_tool("search_restaurants",{"max_price":300,"max_eta":30,"min_spice":4})
                assert not result.isError, result.content
                dish = result.structuredContent["restaurants"][0]["matching_dishes"][0]
                print("Match:", dish["id"], dish["name"], dish["price"])
                add = await s.call_tool("add_to_cart",{"dish_id":dish["id"],"max_total":300})
                assert not add.isError, add.content
                print("Cart:", add.structuredContent["total"])
                bad = await s.call_tool("place_order",{"confirmation_id":"not-valid-token-00000"})
                assert bad.isError
                print("Forged confirmation rejected")
                prev = await s.call_tool("preview_order",{})
                placed = await s.call_tool("place_order",{"confirmation_id":prev.structuredContent["confirmation_id"]})
                assert not placed.isError, placed.content
                print("Placed:", placed.structuredContent["status"])
                order_id = placed.structuredContent["order_id"]
                print("Track:", (await s.call_tool("track_order",{"order_id":order_id})).structuredContent["status"])
                print("Cancel:", (await s.call_tool("cancel_order",{"order_id":order_id})).structuredContent["status"])
if __name__ == "__main__":
    asyncio.run(main())
