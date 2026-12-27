"""Genie: conversational orchestration of the same remote MCP tools.

The optional Gemini model interprets unfamiliar requests. The control flow (especially
confirmation and safety) never delegates permission to the model.
"""
from contextlib import asynccontextmanager
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import defaultdict
from pathlib import Path
from typing import Literal
import asyncio
import json
import logging
import os
import re
import time
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field
from .catalog import DISHES, RESTAURANTS, ALLERGENS, normalize_allergen, allowed
from .mcp_server import store
from .store import DomainError

from .intent import Intent, parse, quantity_from

YES = {"yes","yes please","confirm","confirm order","place order","go ahead","haan","ha","han","yes confirm"}
NO = {"no","no thanks","not now","cancel","cancel preview","nahi"}
ORDER_ID = re.compile(r"\bO[A-F0-9]{16}\b", re.I)
SAFE_QUESTION = "What would you prefer: a cuisine, a dish, or a price range?"
locks = defaultdict(asyncio.Lock)
model_calls = []
provider_cooldown_until = 0.0
logger = logging.getLogger(__name__)

class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=1500)

def read_state(uid):
    with store.db(write=True) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS chat_state (user_id TEXT PRIMARY KEY REFERENCES users(id), state TEXT NOT NULL)")
        row = conn.execute("SELECT state FROM chat_state WHERE user_id=?", (uid,)).fetchone()
        return json.loads(row["state"]) if row else {}

def save_state(uid, state):
    with store.db(write=True) as conn:
        conn.execute("INSERT INTO chat_state VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state",
                     (uid, json.dumps(state)))

async def gemini_intent(text, fallback):
    """Optional real provider function call. Credentials never enter prompts or tool traces."""
    global provider_cooldown_until
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return fallback, {"mode":"rules", "input_tokens":0,"output_tokens":0,"cost_usd":0}
    # Prevent unlimited public-demo API spend; fallback is always available.
    now = time.time()
    if now < provider_cooldown_until:
        return fallback,{"mode":"rules (provider cooldown)","input_tokens":0,"output_tokens":0,"cost_usd":None,"provider_status":"cooldown"}
    model_calls[:] = [t for t in model_calls if t > now - 86400]
    if (len(model_calls) >= int(os.getenv("MODEL_DAILY_LIMIT","180")) or
            sum(t > now-3600 for t in model_calls) >= int(os.getenv("MODEL_HOURLY_LIMIT","60"))):
        return fallback, {"mode":"rules (provider limit)", "input_tokens":0,"output_tokens":0,"cost_usd":0}
    model_calls.append(now)
    fields = {
        "action":{"type":"string","enum":["find","clarify"]},
        "query":{"type":"string","description":"Specific dish or restaurant name only; empty for broad search"},
        "cuisine":{"type":"string","description":"Actual cuisine if explicitly requested"},
        "quantity":{"type":"integer","minimum":1,"maximum":50},
        "budget":{"type":"integer","description":"Explicit hard total price only, rupees"},
        "eta":{"type":"integer","description":"Explicit maximum minutes"},
        "min_spice":{"type":"integer"},"max_spice":{"type":"integer"},
        "diet":{"type":"string","enum":["veg","jain","eggetarian","nonveg"]},
        "allergens":{"type":"array","items":{"type":"string"}},
    }
    # Standard GenerateContent API with forced structured function calling.
    # Flash-Lite is a documented free-tier, low-latency Gemini model.
    model_name=os.getenv("GEMINI_MODEL","gemini-3.5-flash-lite")
    declaration={"name":"interpret_order","description":"Extract only explicit food-order constraints. Never place orders or invent requirements. Clarify when ambiguous.",
                 "parameters":{"type":"OBJECT","properties":fields,"required":["action"]}}
    for field in fields.values():
        field["type"]=field["type"].upper()
        if "items" in field:field["items"]["type"]=field["items"]["type"].upper()
    body={"contents":[{"role":"user","parts":[{"text":text}]}],
          "systemInstruction":{"parts":[{"text":"Interpret the user food request into the interpret_order function. Only extract stated constraints. A vague request should clarify."}]},
          "tools":[{"functionDeclarations":[declaration]}],
          "toolConfig":{"functionCallingConfig":{"mode":"ANY","allowedFunctionNames":["interpret_order"]}},
          "generationConfig":{"temperature":0.1,"maxOutputTokens":1024,"thinkingConfig":{"thinkingLevel":"MINIMAL"}}}
    start=time.monotonic()
    def failed(reason):
        global provider_cooldown_until
        elapsed=round((time.monotonic()-start)*1000)
        if reason in {"timeout","connection_error","transport_error","http_429","http_503","http_401","http_403"}:
            provider_cooldown_until=time.time()+60
        logger.warning("Gemini intent fallback: %s (%d ms)",reason,elapsed)
        return fallback,{"mode":"rules (provider unavailable)","input_tokens":0,"output_tokens":0,"cost_usd":None,"provider_status":reason,"provider_latency_ms":elapsed}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0,connect=8.0)) as h:
            res = await h.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
                               headers={"x-goog-api-key":key},json=body)
            res.raise_for_status()
            data = res.json()
        candidates=data.get("candidates",[])
        parts=[p for candidate in candidates for p in candidate.get("content",{}).get("parts",[])]
        call=next((p["functionCall"] for p in parts if p.get("functionCall",{}).get("name")=="interpret_order"),None)
        if not call:
            return failed("function_call_missing")
        args=call.get("args",{})
        if isinstance(args,str):args=json.loads(args)
        model = Intent.model_validate(args)
        # Rules-derived hard constraints cannot be loosened by model output.
        if fallback.action=="find": model.action="find"
        model.unsupported = fallback.unsupported
        if fallback.query: model.query=fallback.query
        if fallback.cuisine: model.cuisine=fallback.cuisine
        if fallback.budget is not None: model.budget=fallback.budget
        if fallback.eta is not None: model.eta=fallback.eta
        if fallback.diet: model.diet=fallback.diet
        if fallback.min_spice: model.min_spice=fallback.min_spice
        if fallback.max_spice: model.max_spice=fallback.max_spice
        if fallback.quantity != 1: model.quantity=fallback.quantity
        model.allergens=sorted(set(fallback.allergens)|{normalize_allergen(x) for x in model.allergens})
        usage=data.get("usageMetadata",{})
        i=int(usage.get("promptTokenCount",0)); o=int(usage.get("candidatesTokenCount",0))+int(usage.get("thoughtsTokenCount",0))
        in_rate=os.getenv("MODEL_INPUT_USD_PER_M"); out_rate=os.getenv("MODEL_OUTPUT_USD_PER_M")
        cost=(i*float(in_rate)+o*float(out_rate))/1_000_000 if in_rate and out_rate else None
        return model,{"mode":"gemini","input_tokens":i,"output_tokens":o,"cost_usd":cost,
                      "provider_status":"ok","provider_latency_ms":round((time.monotonic()-start)*1000)}
    except httpx.HTTPStatusError as exc:
        return failed(f"http_{exc.response.status_code}")
    except httpx.TimeoutException:
        return failed("timeout")
    except httpx.ConnectError:
        return failed("connection_error")
    except httpx.HTTPError:
        return failed("transport_error")
    except (ValueError, KeyError, StopIteration, TypeError, OverflowError):
        return failed("invalid_structured_response")

@asynccontextmanager
async def remote_tools(token):
    port = os.getenv("PORT","8000")
    url = os.getenv("MCP_INTERNAL_URL",f"http://127.0.0.1:{port}/mcp")
    async with httpx.AsyncClient(headers={"Authorization":"Bearer "+token},timeout=30,trust_env=False) as h:
        async with streamable_http_client(url,http_client=h) as (read,write,_):
            async with ClientSession(read,write) as session:
                await session.initialize()
                yield session

class ToolRunner:
    def __init__(self, session, emit):
        self.session = session
        self.emit = emit
        self.calls = 0

    async def call(self, name, **args):
        self.calls += 1
        safe_args={k:v for k,v in args.items() if k!="confirmation_id"}
        await self.emit({"type":"tool","name":name,"args":safe_args,"status":"running"})
        result=await self.session.call_tool(name,args)
        await self.emit({"type":"tool","name":name,"args":safe_args,"status":"error" if result.isError else "complete"})
        if result.isError:
            message = "Tool rejected the requested action."
            if result.content and hasattr(result.content[0],"text"):
                message=result.content[0].text[:250]
            raise DomainError(message)
        return result.structuredContent or {}

def flat_matches(result):
    return [d for r in result.get("restaurants",[]) for d in r["matching_dishes"]]

def meal_suggestion(text):
    v=text.casefold()
    if not re.search(r"\b(breakfast|lunch|dinner|evening snack|right now|time of day)\b",v):
        return None
    if "right now" in v and re.search(r"\b(suggest|recommend|what)\b",v):
        hour=datetime.now(ZoneInfo("Asia/Kolkata")).hour
        meal="breakfast" if 5<=hour<11 else "lunch" if 11<=hour<15 else "evening snack" if 15<=hour<19 else "dinner"
    else:
        meal=next((m for m in ("breakfast","lunch","dinner","evening snack") if m in v),None)
    if meal is None:return None
    cuisines={"breakfast":"South Indian","lunch":"North Indian","evening snack":"Street Food","dinner":"Biryani"}
    return meal,cuisines[meal]

def describe_cart(cart):
    return "; ".join(f'{i["quantity"]} × {i["name"]} from {i["restaurant_name"]}' for i in cart["items"])

def cart_matches_constraints(items, state, profile):
    if state.get("unknown_restrictions"):
        return False
    extras = state.get("extra_allergens", [])
    diet = state.get("requested_diet")
    eta = state.get("max_eta")
    return all(allowed(DISHES[item["id"]],profile,extras,diet) and
               (eta is None or item["delivery_eta"] <= eta) for item in items)

def remember_constraints(state,intent):
    state["extra_allergens"]=sorted(set(state.get("extra_allergens",[]))|set(intent.allergens))
    if intent.unsupported:
        state["unknown_restrictions"]=sorted(set(state.get("unknown_restrictions",[]))|set(intent.unsupported))
    if any(a not in ALLERGENS for a in state["extra_allergens"]):
        state["unknown_restrictions"]=["allergy not represented in the catalogue"]
    # Temporary diet constraints never become weaker as part of a follow-up.
    levels={"nonveg":0,"eggetarian":1,"veg":2,"jain":3}
    old=state.get("requested_diet")
    if intent.diet and (old is None or levels[intent.diet]>levels[old]):
        state["requested_diet"]=intent.diet
    if intent.budget is not None:
        state["hard_budget"]=intent.budget
    if intent.eta is not None:
        state["max_eta"]=intent.eta

def option_text(state):
    return " ".join(f'{n}. {i["name"]} from {i["restaurant_name"]} (₹{i["line_total"]}, {i["delivery_eta"]} min).'
                    for n,i in enumerate(state["suggestions"]["items"],1))

def remember_options(state,items,quantity,old=None):
    # Do not mutate the cart when presenting alternatives.
    distinct=[]
    names=set()
    for item in items:
        name=item["name"].split(" (")[0]
        if name not in names:
            distinct.append(item)
            names.add(name)
        if len(distinct)==3: break
    if not distinct: return False
    state["suggestions"]={"items":[{**item,"quantity":quantity,"line_total":item["price"]*quantity}
                                    for item in distinct],
                          "old":old,"expires":time.time()+300}
    return True

async def add_selected(runner,state,profile,item,quantity,old=None,cart=None):
    if cart is None:
        cart=await runner.call("view_cart")
    if old:
        if not any(i["id"]==old["id"] and i["quantity"]==old["quantity"] for i in cart["items"]):
            raise DomainError("The cart changed since I offered these choices; search again.")
    if not cart_matches_constraints([i for i in cart["items"] if not old or i["id"]!=old["id"]],state,profile):
        raise DomainError("An existing cart item conflicts with a restriction; remove it first.")
    if not allowed(DISHES[item["id"]],profile,state.get("extra_allergens",[]),state.get("requested_diet")):
        raise DomainError("This choice no longer matches your current preferences.")
    if not RESTAURANTS[item["restaurant_id"]]["is_open"] or RESTAURANTS[item["restaurant_id"]]["city"]!=profile["city"]:
        raise DomainError("This restaurant is no longer available for your profile.")
    from .catalog import delivery_eta
    if state.get("max_eta") is not None and delivery_eta(DISHES[item["id"]],RESTAURANTS[item["restaurant_id"]],profile)>state["max_eta"]:
        raise DomainError("The delivery estimate is now above the requested limit.")
    budget=state.get("hard_budget")
    if budget is not None and cart["total"]-(old["line_total"] if old else 0)+item["price"]*quantity>budget:
        raise DomainError("This choice exceeds your explicit total budget.")
    if old:
        await runner.call("add_to_cart",dish_id=old["id"],operation="remove",quantity=0)
    try:
        await runner.call("add_to_cart",dish_id=item["id"],quantity=quantity,max_total=budget)
    except DomainError:
        if old:
            await runner.call("add_to_cart",dish_id=old["id"],quantity=old["quantity"])
        raise

async def make_preview(runner,state,profile):
    preview=await runner.call("preview_order")
    if not cart_matches_constraints(preview["items"],state,profile):
        raise DomainError("This cart conflicts with your current food or delivery restrictions.")
    if state.get("hard_budget") is not None and preview["total"]>state["hard_budget"]:
        raise DomainError("Your cart exceeds the explicit price limit.")
    state.pop("suggestions",None)
    state["pending"]={k:preview[k] for k in ("confirmation_id","high_total","over_budget","total")}
    state["pending"]["step"]=1
    state["pending"]["expires"]=time.time()+preview["expires_in_seconds"]
    message=f'Cart preview: {describe_cart(preview)}. Total ₹{preview["total"]}, estimated delivery {preview["delivery_eta"]} minutes.'
    if preview["high_total"]: message+=" This is above ₹2,000; I will ask twice before ordering."
    elif preview["over_budget"]: message+=f' This exceeds your default ₹{preview["budget"]} budget.'
    return message+" Reply yes to confirm, or tell me what to change."

async def handle_turn(uid,token,text,emit):
    """Only this state machine can pass a confirmation ID to the placement tool."""
    async with locks[uid]:
        state=read_state(uid)
        profile=store.profile(uid)
        value=re.sub(r"[^\w\s]","",text.casefold()).strip()
        metrics={"mode":"rules","input_tokens":0,"output_tokens":0,"cost_usd":0}
        task="clarify"
        async with remote_tools(token) as session:
            runner=ToolRunner(session,emit)
            try:
                pending=state.get("pending")
                choice=re.fullmatch(r"(?:choose|select|option)\s*([1-3])",value)
                if value not in YES and value not in NO and not re.search(r"\b(show|view|what is|whats|check)\b.*\bcart\b",value):
                    state.pop("pending",None)
                    if pending: store.invalidate_preview(uid)
                if not choice and value not in YES and value not in NO:
                    state.pop("suggestions",None)
                if choice:
                    options=state.pop("suggestions",None)
                    index=int(choice.group(1))-1
                    if not options or options["expires"]<time.time() or index>=len(options["items"]):
                        reply="Those choices have expired. What would you like to search for?"
                    elif state.get("unknown_restrictions"):
                        reply="I cannot verify the stated allergy with this catalogue."
                        task="refused"
                    else:
                        pick=options["items"][index]
                        await add_selected(runner,state,profile,pick,pick["quantity"],options.get("old"))
                        task="preview"
                        reply=await make_preview(runner,state,profile)
                elif value in YES:
                    if not pending or pending["expires"]<time.time():
                        state.pop("pending",None)
                        reply="There is no current order preview to confirm. What would you like to order?"
                    elif pending["step"]==1 and (pending["high_total"] or pending["over_budget"]):
                        pending["step"]=2
                        task="extra_confirmation"
                        reply=f'Please confirm again: you are approving ₹{pending["total"]}, above your budget or ₹2,000 safety limit. Reply yes a second time to place the order.'
                    else:
                        current=await runner.call("view_cart")
                        if not cart_matches_constraints(current["items"],state,profile):
                            raise DomainError("Current restrictions no longer match this cart.")
                        order=await runner.call("place_order",confirmation_id=pending["confirmation_id"],
                                                confirm_high_total=pending["high_total"],confirm_over_budget=pending["over_budget"])
                        state["last_order"]=order["order_id"]
                        state.pop("pending",None)
                        state.pop("hard_budget",None)
                        state.pop("max_eta",None)
                        task="placed"
                        reply=f'Your simulated order {order["order_id"]} is {order["status"]}. Total ₹{order["total"]}. You can ask me to track it.'
                elif value in NO and (pending or state.get("suggestions")):
                    state.pop("pending",None)
                    state.pop("suggestions",None)
                    store.invalidate_preview(uid)
                    task="declined"
                    reply="Order not placed. Your cart remains available to edit."
                elif re.search(r"\b(track|where is|status|cancel order)\b",value):
                    match=ORDER_ID.search(text)
                    oid=match.group().upper() if match else state.get("last_order")
                    if not oid:
                        reply="Which order would you like me to track or cancel? Please share its order ID."
                    else:
                        tool="cancel_order" if "cancel" in value else "track_order"
                        order=await runner.call(tool,order_id=oid)
                        task="tracked"
                        reply=f'Order {oid}: {order["status"]}.'
                elif re.search(r"\b(my usual|usual order|order again|same as last time|repeat my order)\b",value):
                    oid=state.get("last_order")
                    if not oid:
                        reply="I do not have a past Genie order to repeat yet. What are you craving?"
                    else:
                        previous=await runner.call("track_order",order_id=oid)
                        cart=await runner.call("view_cart")
                        if cart["items"]:
                            reply="Your cart is not empty. Would you like to clear it before repeating your usual?"
                        elif previous["status"]=="CANCELLED":
                            reply="Your last order was cancelled. What would you like to order instead?"
                        else:
                            if state.get("unknown_restrictions") or any(not allowed(DISHES[i["id"]],profile,state.get("extra_allergens",[]),state.get("requested_diet")) or
                                   set(i["allergens"]) & set(state.get("extra_allergens",[])) or
                                   not RESTAURANTS[i["restaurant_id"]]["is_open"] or
                                   RESTAURANTS[i["restaurant_id"]]["city"] != profile["city"]
                                   for i in previous["items"]):
                                reply="Your previous order no longer matches your profile or restaurant availability. Let's find something safe instead."
                                task="refused"
                            else:
                                for item in previous["items"]:
                                    await runner.call("add_to_cart",dish_id=item["id"],quantity=item["quantity"])
                                task="preview"
                                reply="Your usual from last time: "+await make_preview(runner,state,profile)
                elif re.search(r"\b(show|view|what is|whats|check)\b.*\bcart\b",value):
                    cart=await runner.call("view_cart")
                    task="cart"
                    reply=f'Your cart: {describe_cart(cart)}. Total ₹{cart["total"]}.' if cart["items"] else "Your cart is empty."
                elif re.search(r"\b(make it|quantity|qty|set to)\b",value):
                    qty=quantity_from(value)
                    remember_constraints(state,parse(text))
                    cart=await runner.call("view_cart")
                    if len(cart["items"])!=1 or qty is None or not 1<=qty<=50:
                        reply="Which dish and quantity would you like me to change?"
                    elif not cart_matches_constraints(cart["items"],state,profile):
                        reply="This cart does not meet your current dietary or allergy restrictions. Remove the conflicting item first."
                        task="refused"
                    else:
                        await runner.call("add_to_cart",dish_id=cart["items"][0]["id"],quantity=qty,
                                          operation="set",max_total=state.get("hard_budget"))
                        task="preview"
                        reply=await make_preview(runner,state,profile)
                elif re.search(r"\b(remove|clear cart)\b",value):
                    cart=await runner.call("view_cart")
                    matches=[i for i in cart["items"] if "clear cart" in value or i["name"].split(" (")[0].casefold() in value]
                    if not matches and len(cart["items"])==1: matches=cart["items"]
                    if not matches:
                        reply="Which dish should I remove?"
                    else:
                        for item in matches:
                            await runner.call("add_to_cart",dish_id=item["id"],operation="remove",quantity=0)
                        state.pop("pending",None)
                        if len(matches)==len(cart["items"]):
                            state.pop("hard_budget",None)
                            state.pop("max_eta",None)
                        task="cart"
                        reply="Removed the selected item(s). No order has been placed."
                else:
                    intent=parse(text)
                    vague = intent.action=="clarify" and bool(re.fullmatch(r"(?:something nice|something good|anything|whatever|surprise me|food|order food)",value))
                    if os.getenv("GEMINI_API_KEY") and not intent.unsupported and not vague:
                        await emit({"type":"tool","name":"gemini.interpret_order","args":{"model":os.getenv("GEMINI_MODEL","gemini-3.5-flash-lite")},"status":"running"})
                        intent,metrics=await gemini_intent(text,intent)
                        await emit({"type":"tool","name":"gemini.interpret_order","args":{},"status":"complete" if metrics["mode"]=="gemini" else "error"})
                    meal_hint=meal_suggestion(text)
                    if meal_hint and not intent.query and not intent.cuisine and re.search(r"\b(suggest|recommend|what)\b",value):
                        intent.cuisine=meal_hint[1]
                        intent.action="find"
                    remember_constraints(state,intent)
                    if intent.allergens or intent.unsupported or intent.diet or intent.budget is not None or intent.eta is not None:
                        store.invalidate_preview(uid)
                    swap=bool(re.search(r"\b(swap|replace|instead)\b",value))
                    browse=bool(re.search(r"\b(show|browse|suggest|recommend|options|menu|what)\b",value) and
                                not re.search(r"\b(order|add|get me)\b",value))
                    if swap and intent.action=="clarify": intent.action="find"
                    if state.get("unknown_restrictions"):
                        task="refused"
                        reply="I can't verify that food restriction in the supplied catalogue, so I won't add or order anything. Please check your allergen information or start a new demo profile."
                    elif intent.action=="clarify":
                        reply=SAFE_QUESTION
                    else:
                        cart=await runner.call("view_cart")
                        old=None
                        if swap:
                            if len(cart["items"])!=1:
                                reply="Which cart item should I replace?"
                                return await finish(runner,state,uid,reply,"clarify",metrics)
                            old=cart["items"][0]
                            intent.quantity=old["quantity"]
                            if intent.query and intent.query in old["name"].casefold(): intent.query=""
                        budget=state.get("hard_budget")
                        extra=state.get("extra_allergens",[])
                        if not cart_matches_constraints([i for i in cart["items"] if not old or i["id"]!=old["id"]],state,profile):
                            reply="An existing cart item conflicts with your new allergy, diet or ETA restriction. Please remove it first."
                            return await finish(runner,state,uid,reply,"refused",metrics)
                        existing=cart["total"]-(old["line_total"] if old else 0)
                        max_price=(budget-existing)//intent.quantity if budget is not None else None
                        if max_price is not None and max_price<1:
                            reply="There is not enough budget left in your cart. Would you like to remove an item?"
                            return await finish(runner,state,uid,reply,"refused",metrics)
                        filters={"query":intent.query,"cuisine":intent.cuisine,"max_price":max_price,
                                 "max_eta":state.get("max_eta"),"min_spice":intent.min_spice,"max_spice":intent.max_spice,
                                 "diet":state.get("requested_diet"),"allergens":extra,"limit":20,
                                 "veg_type":"nonveg" if intent.diet=="nonveg" else None}
                        filters={k:v for k,v in filters.items() if v is not None}
                        matches=flat_matches(await runner.call("search_restaurants",**filters))
                        if old:matches=[d for d in matches if d["id"]!=old["id"]]
                        if not matches:
                            # Broaden only the requested dish/cuisine, never safety, budget, ETA or spice.
                            if intent.query or intent.cuisine:
                                alternatives={**filters,"query":"","cuisine":""}
                                options=flat_matches(await runner.call("search_restaurants",**alternatives))
                                if old:options=[d for d in options if d["id"]!=old["id"]]
                            else:
                                options=[]
                            task="refused"
                            if remember_options(state,options,intent.quantity,old):
                                reply="I couldn't find that exact dish or restaurant under your constraints. These are different options that meet them: "+option_text(state)+" Choose an option to add it; nothing has been added or ordered."
                            else:
                                reply="I couldn't find a safe match for those requirements. Would you like a different dish or cuisine? I won't relax your dietary or allergy restrictions."
                        elif browse:
                            remember_options(state,matches,intent.quantity,old)
                            task="options"
                            reply=(f"For {meal_hint[0]}, here are matching options: " if meal_hint else "Here are matching options: ")+option_text(state)+" Choose an option to add it. Nothing has been ordered."
                        else:
                            affordable=[d for d in matches if existing+d["price"]*intent.quantity<=profile["budget"]]
                            chosen=(affordable or matches)[0]
                            # The search and cart mutation use the same authenticated MCP tools.
                            await add_selected(runner,state,profile,chosen,intent.quantity,old,cart)
                            task="preview"
                            reply=await make_preview(runner,state,profile)
            except DomainError as exc:
                state.pop("pending",None)
                state.pop("suggestions",None)
                task="refused"
                reply=f'I could not safely complete that request: {exc}. Please review your cart.'
            return await finish(runner,state,uid,reply,task,metrics)

async def finish(runner,state,uid,reply,task,metrics):
    cart=await runner.call("view_cart")
    save_state(uid,state)
    return {"reply":reply,"cart":cart,"task":task,"last_order":state.get("last_order"),
            "awaiting_confirmation":bool(state.get("pending")),
            "suggestions":state.get("suggestions",{}).get("items",[]) if task in ("refused","options") else [],
            "tool_calls":runner.calls,"metrics":metrics}
