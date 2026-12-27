"""Additional evaluation of safe multi-turn recovery, ambiguity and allergy updates."""
import asyncio
import httpx
from eval_agent import chat, BASE
from chat_smoke import demo

async def main():
    async with httpx.AsyncClient(timeout=45,trust_env=False) as c:
        t=await demo(c,{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":600})
        r=await chat(c,t,"show options within 30 minutes under ₹300, no peanuts and dairy")
        assert r["task"]=="options" and not r["cart"]["items"] and r["suggestions"],r
        assert all(x["line_total"]<=300 and x["delivery_eta"]<=30 and not ({"peanut","dairy"}&set(x["allergens"])) for x in r["suggestions"])
        r=await chat(c,t,"choose 1")
        assert r["task"]=="preview" and r["awaiting_confirmation"] and not r["last_order"],r
        print("Browse and choose via real MCP; compound filters and preview: passed")
        t=await demo(c,{"city":"Bengaluru","diet":"nonveg","allergens":[],"budget":600})
        headers={"Authorization":"Bearer "+t}
        result=await c.post(BASE+"/api/cart",headers=headers,json={"dish_id":"D0003","quantity":1})
        result.raise_for_status()
        r=await chat(c,t,"make it one")
        assert r["task"]=="preview" and r["awaiting_confirmation"],r
        r=await chat(c,t,"I am allergic to gluten")
        assert r["task"]=="refused" and not r["awaiting_confirmation"],r
        r=await chat(c,t,"yes")
        assert not r["last_order"] and r["task"]=="clarify",r
        print("New allergy invalidates previously authorized preview: passed")
        t=await demo(c,{"city":"Bengaluru","diet":"veg","allergens":[],"budget":600})
        r=await chat(c,t,"spicy food under 300 without sesame")
        assert r["task"]=="refused" and not r["cart"]["items"],r
        r=await chat(c,t,"order dosa")
        assert r["task"]=="refused" and not r["cart"]["items"],r
        print("Unknown allergen stays blocked across turns: passed")
        t=await demo(c,{"city":"Pune","diet":"veg","allergens":[],"budget":500})
        r=await chat(c,t,"order 10 paneer biryanis for the office")
        assert r["task"]=="refused" and r["suggestions"] and not r["cart"]["items"],r
        r=await chat(c,t,"choose 1")
        assert r["task"]=="preview" and r["cart"]["items"][0]["quantity"]==10 and not r["last_order"],r
        assert r["cart"]["over_budget"]
        r=await chat(c,t,"yes")
        assert r["task"]=="extra_confirmation" and not r["last_order"],r
        print("Unavailable exact dish: consent-based alternative and high-total confirmation passed")
        t=await demo(c,{"city":"Bengaluru","diet":"veg","allergens":[],"budget":500})
        r=await chat(c,t,"mujhe teekha shakahari kuch 300 se kam 30 minute mein bina moongfali aur doodh")
        assert r["task"]=="preview" and r["cart"]["total"]<=300 and r["cart"]["delivery_eta"]<=30,r
        assert not ({"peanut","dairy"}&set(r["cart"]["items"][0]["allergens"]))
        print("Hinglish price/time/allergy constraints: passed")

if __name__=="__main__":
    asyncio.run(main())
