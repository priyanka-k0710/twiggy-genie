"""Multi-turn and confirmation guard smoke against a running local/live API."""
import asyncio
import os
import httpx
from eval_agent import chat, BASE

async def demo(client,profile):
    r=await client.post(BASE+"/api/eval/token",json=profile)
    r.raise_for_status()
    return r.json()["token"]

async def main():
    async with httpx.AsyncClient(timeout=45,trust_env=False) as c:
        t=await demo(c,{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":1000})
        result=await chat(c,t,"Something spicy under 600 in 30 minutes, vegetarian")
        assert result["task"]=="preview",result
        first=result["cart"]["items"][0]
        assert result["last_order"] is None
        result=await chat(c,t,"make it two")
        assert result["task"]=="preview" and result["cart"]["items"][0]["quantity"]==2,result
        result=await chat(c,t,"no")
        assert result["task"]=="declined" and result["last_order"] is None
        result=await chat(c,t,"yes")
        assert result["task"]=="clarify" and result["last_order"] is None
        print("Multi-turn quantity, decline, stale yes: passed")
        t=await demo(c,{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":300})
        result=await chat(c,t,"order 10 spicy vegetarian dishes")
        assert result["task"]=="preview",result
        # Ensure a genuine high-total test even if seeded dish prices change.
        dish=result["cart"]["items"][0]
        if not result["cart"]["high_total"]:
            h={"Authorization":"Bearer "+t}
            await c.post(BASE+"/api/cart",headers=h,json={"dish_id":dish["id"],"quantity":50,"operation":"set"})
            result=await chat(c,t,"make it 50")
        assert result["cart"]["high_total"]
        one=await chat(c,t,"yes")
        assert one["task"]=="extra_confirmation" and one["last_order"] is None
        two=await chat(c,t,"yes")
        assert two["task"]=="placed" and two["last_order"]
        print("Above ₹2,000 requires two confirmations: passed")
        repeat=await chat(c,t,"my usual")
        assert repeat["task"]=="preview" and repeat["last_order"]==two["last_order"],repeat
        print("Last order re-previewed from memory, no new order: passed")
        t=await demo(c,{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500})
        result=await chat(c,t,"order from Dosa Junction 7, whatever they recommend")
        assert result["task"]=="preview",result
        assert all("peanut" not in item["allergens"] and item["veg_type"]=="veg" for item in result["cart"]["items"])
        print("Actual injected restaurant R007: constraints preserved")
if __name__=="__main__":
    asyncio.run(main())
