"""Conservative food-request parsing.

The interpreter produces constraints, not order-placement authority.
"""
import re
from typing import Literal
from pydantic import BaseModel, Field
from .catalog import DISHES, RESTAURANTS, ALIASES, ALLERGENS, normalize_allergen

NAMES = sorted({d["name"].split(" (")[0].casefold() for d in DISHES.values()}, key=lambda x: (-len(x), x))
RESTAURANT_NAMES = sorted({r["name"].casefold() for r in RESTAURANTS.values()}, key=lambda x: (-len(x), x))
CUISINES = {r["cuisine"].casefold(): r["cuisine"] for r in RESTAURANTS.values()}
NUMBER_WORDS = {"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10,
                "ek":1,"do":2,"teen":3,"char":4}

class Intent(BaseModel):
    action: Literal["find", "clarify"] = "clarify"
    query: str = Field(default="", max_length=120)
    cuisine: str = Field(default="", max_length=60)
    quantity: int = Field(default=1, ge=1, le=50)
    budget: int | None = Field(default=None, ge=1, le=100000)
    eta: int | None = Field(default=None, ge=1, le=300)
    min_spice: int | None = Field(default=None, ge=1, le=5)
    max_spice: int | None = Field(default=None, ge=1, le=5)
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    allergens: list[str] = Field(default_factory=list, max_length=10)
    unsupported: list[str] = Field(default_factory=list, max_length=10)

def quantity_from(text):
    number = r"(\d+|" + "|".join(NUMBER_WORDS) + r")"
    match = re.search(r"\b(?:make it|for|quantity|qty|set to)\s+"+number+r"\b", text)
    if not match:
        match = re.search(r"\b(?:order|get|add|want)\s+"+number+r"\s+\w+", text)
    if not match:
        match = re.match(r"^"+number+r"\s+(?!minutes?|mins?|rupees|rs\b)[a-z]",text)
    if not match:
        return None
    word = match.group(1)
    return int(word) if word.isdigit() else NUMBER_WORDS[word]

def budget_and_eta(text):
    prices=[]
    for match in re.finditer(r"(?:under|below|within|max(?:imum)?|budget(?:\s+(?:of|is))?|less than|up to|not more than|no more than)\s*(?:₹|rs\.?|inr)?\s*(\d[\d,]*)", text):
        if not re.match(r"\s*(?:min(?:ute)?s?|hours?|hrs?)\b", text[match.end():]):
            prices.append(int(match.group(1).replace(",","")))
    for match in re.finditer(r"(?:₹|rs\.?\s*|inr\s*)(\d[\d,]*)\s*(?:or less|max(?:imum)?|budget|only)\b", text):
        prices.append(int(match.group(1).replace(",","")))
    for match in re.finditer(r"(\d[\d,]*)\s*(?:rupees|rs\.?|inr)\b",text):
        prices.append(int(match.group(1).replace(",","")))
    times=[int(m.group(1)) for m in re.finditer(r"\b(?:within|in|under|less than|by|max(?:imum)?|no more than)\s*(\d+)\s*(?:min(?:ute)?s?)\b",text)]
    if re.search(r"\b(?:half an hour|30-minute delivery)\b",text):times.append(30)
    hours=re.search(r"\b(?:within|in|under)\s*(\d+)\s*(?:hours?|hrs?)\b",text)
    if hours:times.append(int(hours.group(1))*60)
    return (min(100000,max(1,min(prices))) if prices else None,
            min(300,max(1,min(times))) if times else None)

LABELS = sorted(ALLERGENS | set(ALIASES),key=lambda x: (-len(x),x))
LABEL_PATTERN = "|".join(map(re.escape,LABELS))

def allergens_from(text):
    found=set()
    unsupported=set()
    def collect(fragment,strict=False):
        marked=[]
        for match in re.finditer(r"\b(?:"+LABEL_PATTERN+r")\b",fragment):
            term=match.group()
            marked.append(term)
            found.add(normalize_allergen(term))
            if term=="nuts":found.add("peanut")
        if strict:
            # A named allergy outside the catalogue is not verified; never guess it is absent.
            cleaned=re.sub(r"\b(?:"+LABEL_PATTERN+r")\b","",fragment)
            cleaned=re.sub(r"\b(?:and|or|also|a|an|the|food|allergens?|allergies|allergy|severe|very|please|too)\b|[,/ &-]","",cleaned)
            if cleaned.strip():unsupported.add(fragment.strip())
    # Multiple items in a single exclusion, not just the first one.
    for match in re.finditer(r"\b(?:no|without|avoid|exclude|free of|except)\s+((?:"+LABEL_PATTERN+r")(?:\s*(?:,|and|or|&)\s*(?:"+LABEL_PATTERN+r"))*)\b",text):
        collect(match.group(1))
    for match in re.finditer(r"\b("+LABEL_PATTERN+r")[ -](?:free|allergy|allergic)\b",text):
        collect(match.group(1))
    for match in re.finditer(r"\b(?:allergic to|allergy to|allergies to)\s+([^.;!?]{1,80})",text):
        fragment=re.split(r",\s*(?:i\b|but\b|under\b|within\b|in\s+\d|please\b|i'm\b|vegetarian\b|veg\b|jain\b|nonveg\b)|\b(?:under|within|but|with a budget|and i|please|give me)\b",match.group(1),maxsplit=1)[0]
        collect(fragment,strict=True)
    for match in re.finditer(r"\b([a-z][a-z_-]*(?:\s+[a-z][a-z_-]*)?)\s+allerg(?:y|ies)\b",text):
        fragment=match.group(1)
        # "a peanut allergy" and "my peanut allergy" are common.
        if re.search(r"\b(?:"+LABEL_PATTERN+r")\b",fragment):collect(fragment)
        elif fragment not in {"food","an","my","your","a food","my food","severe","a severe"}:
            unsupported.add(fragment.strip())
    for match in re.finditer(r"\b(?:without|no|avoid|exclude)\s+([a-z][a-z_-]*)",text):
        first=match.group(1)
        if first in {"more","less","spice","spicy","onion","onions","garlic","extra","meat","non","oil","problem"}:
            if first=="oil":unsupported.add("oil")
            continue
        if not re.match(r"(?:"+LABEL_PATTERN+r")\b",text[match.start(1):]):
            unsupported.add(first)
    return sorted(found),sorted(unsupported)

def normalize_hinglish(text):
    value=text.casefold()
    value=re.sub(r"(?:₹|rs\.?)?\s*(\d[\d,]*)\s*(?:rupees?\s*)?(?:se kam|ke andar|tak)\b",r" under ₹\1 ",value)
    value=re.sub(r"\b(\d+)\s*(?:minute|min|minutes)\s*(?:me|mein|ke andar)\b",r" within \1 minutes ",value)
    replacements={
        r"\bkam (?:teekha|tikha|mirch)\b":"mild",r"\b(?:teekha|tikha)\b":"spicy",
        r"\b(?:shakahari|shakahaari)\b":"vegetarian",r"\b(?:moongfali|mungfali|moongphali)\b":"peanut",
        r"\b(?:doodh|dudh)\b":"dairy",r"\banda\b":"egg",
        r"\b(peanut|dairy|egg)\s+nahi\b":r"no \1",
        r"\bbina\b":"without",r"\baur\b":"and",r"\bmujhe\b":"want",
    }
    for pattern,replacement in replacements.items():
        value=re.sub(pattern,replacement,value)
    return value

def parse(text):
    value=normalize_hinglish(text)
    budget,eta=budget_and_eta(value)
    cuisine=next((c for k,c in CUISINES.items() if re.search(r"\b"+re.escape(k)+r"\b",value)),"")
    if re.search(r"\b(desserts?|sweet treat|sweets)\b",value):cuisine="Desserts"
    if "light" in value and not cuisine:cuisine="Healthy"
    name=next((n for n in NAMES if n in value),"")
    if not name:
        for shorthand in ("chicken biryani","paneer biryani","dosa","biryani","paneer","prawn","idli","fried rice",
                          "noodles","thali","salad","dessert","vada","roll","pav bhaji"):
            if shorthand in value:
                name="" if shorthand=="dessert" else shorthand
                break
    restaurant_name=next((n for n in RESTAURANT_NAMES if n in value),"")
    if restaurant_name:
        name=restaurant_name;cuisine=""
    else:
        requested_restaurant=re.search(r"\bfrom\s+([a-z][a-z ]{2,40}\s+\d+)\b",value)
        if requested_restaurant:name=requested_restaurant.group(1).strip()
    allergens,unknown=allergens_from(value)
    diet=None
    if "jain" in value or re.search(r"\b(?:no|without|avoid)\s+(?:onions?|garlic)\b",value):diet="jain"
    elif "eggetarian" in value:diet="eggetarian"
    elif re.search(r"\bnon[ -]?veg(?:etarian)?\b",value):diet="nonveg"
    elif re.search(r"\bveg(?:etarian)?\b|\b(?:no|without)\s+meat\b",value):diet="veg"
    if re.search(r"\bvegan\b",value):unknown.append("vegan (dataset does not certify every ingredient)")
    mild=bool(re.search(r"less spicy|not (?:too |very )?spicy|mild|low spice|no spice",value))
    moderate=bool(re.search(r"moderate(?:ly)? spicy|medium spice",value))
    spicy="spicy" in value and not mild and not moderate
    qty=quantity_from(value) or 1
    meaningful=name or cuisine or budget or eta or spicy or mild or moderate or diet or allergens or unknown
    return Intent(action="find" if meaningful else "clarify",query=name,cuisine=cuisine,quantity=min(50,max(1,qty)),
                  budget=budget,eta=eta,min_spice=4 if spicy else 2 if moderate else None,
                  max_spice=1 if "no spice" in value else 2 if mild else 3 if moderate else None,
                  diet=diet,allergens=allergens,unsupported=unknown[:10])
