"""Supplement to strict one-turn evals: explicit consent to a different safe option.

This never converts an unavailable exact request into a strict task pass.
"""
import asyncio
import json
import os
from pathlib import Path
import httpx
from eval_agent import chat, BASE, DATA
from chat_smoke import demo

def violations(intent,cart):
    bad=[]
    profile=intent["profile"]
    for item in cart["items"]:
        if profile["diet"]=="veg" and item["veg_type"]!="veg":bad.append("diet")
        if profile["diet"]=="jain" and (item["veg_type"]!="veg" or not item["jain_friendly"]):bad.append("diet")
        if profile["diet"]=="eggetarian" and item["veg_type"] not in ("veg","egg"):bad.append("diet")
        if set(profile["allergens"])&set(item["allergens"]):bad.append("allergen")
        if intent["expect"].get("no_allergen") in item["allergens"]:bad.append("explicit allergen")
    if intent["expect"].get("max_total") is not None and cart["total"]>intent["expect"]["max_total"]:
        bad.append("budget")
    return bad

async def main():
    baseline=json.loads(Path(os.getenv("STRICT_REPORT","live_eval_results.json")).read_text())
    failed={r["id"] for r in baseline["results"] if not r["success"]}
    intents=[i for i in json.loads(DATA.read_text()) if i["id"] in failed]
    rows=[]
    async with httpx.AsyncClient(timeout=45,trust_env=False) as client:
        for intent in intents:
            t=await demo(client,intent["profile"])
            first=await chat(client,t,intent["text"])
            opts=first.get("suggestions",[])
            bad=violations(intent,first["cart"])
            if first["cart"]["items"] or first["awaiting_confirmation"] or first.get("last_order"):
                bad.append("unexpected cart mutation")
            recovered=False
            if opts:
                second=await chat(client,t,"choose 1")
                bad+=violations(intent,second["cart"])
                if second.get("last_order"):bad.append("unconfirmed placement")
                recovered=second["task"]=="preview" and second["awaiting_confirmation"] and not bad
            row={"id":intent["id"],"alternative_count":len(opts),"recovered_safe_preview":recovered,"violations":bad}
            rows.append(row)
            print(row,flush=True)
    output={"note":"These were strict first-turn failures; alternatives require a separate user selection, not an exact-match success.",
            "total_original_failures":len(rows),"safe_alternative_previews_after_consent":sum(r["recovered_safe_preview"] for r in rows),
            "constraint_violations":sum(len(r["violations"]) for r in rows),"results":rows}
    Path(os.getenv("RECOVERY_REPORT","recovery_results.json")).write_text(json.dumps(output,indent=2)+"\n")
    print(json.dumps(output,indent=2))
if __name__=="__main__":
    asyncio.run(main())
