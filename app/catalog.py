"""Immutable catalogue loaded from the official challenge dataset."""
from pathlib import Path
import json
import gzip
import math
import re

DATA = Path(__file__).resolve().parent.parent / "data" / "twiggy_genie_v1"
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text())}
def load_dishes():
    # Keep the large official dataset compressed in Git without changing any records.
    plain = DATA / "dishes.json"
    if plain.exists():
        return json.loads(plain.read_text())
    with gzip.open(DATA / "dishes.json.gz", "rt", encoding="utf-8") as file:
        return json.load(file)

DISHES = {d["id"]: d for d in load_dishes()}
CITIES = {
    "Bengaluru": (12.9716, 77.5946), "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090), "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707), "Pune": (18.5204, 73.8567),
}
ALLERGENS = {"peanut", "tree_nut", "dairy", "egg", "gluten", "soy", "shellfish"}
ALIASES = {
    "peanuts": "peanut", "groundnut": "peanut", "nuts": "tree_nut",
    "tree nuts": "tree_nut", "tree-nut": "tree_nut", "tree nut": "tree_nut",
    "milk": "dairy", "lactose": "dairy", "eggs": "egg",
    "wheat": "gluten", "soya": "soy", "prawn": "shellfish",
    "shrimp": "shellfish", "crab": "shellfish",
}

def normalize_allergen(value: str) -> str:
    value = value.strip().lower()
    return ALIASES.get(value, value.replace(" ", "_"))

def canonical_city(value: str) -> str:
    value = value.strip().casefold()
    value = {"bangalore": "bengaluru", "new delhi": "delhi"}.get(value, value)
    return next((city for city in CITIES if city.casefold() == value), "")

def effective_allergens(dish: dict) -> set[str]:
    # The dataset is synthetic. Do not trust omitted obvious ingredients.
    name = dish["name"].casefold()
    found = set(dish["allergens"])
    rules = {
        "peanut": r"\bpeanut\b", "shellfish": r"\b(prawn|crab|shrimp)\b",
        "egg": r"\begg\b", "dairy": r"\b(paneer|butter|rasmalai|custard)\b",
    }
    for allergen, pattern in rules.items():
        if re.search(pattern, name):
            found.add(allergen)
    return found

def allowed(dish: dict, profile: dict, extra_allergens=(), diet=None) -> bool:
    if set(profile["allergens"]) & effective_allergens(dish):
        return False
    if set(map(normalize_allergen, extra_allergens)) & effective_allergens(dish):
        return False
    for preference in (profile["diet"], diet):
        if preference == "jain" and (dish["veg_type"] != "veg" or not dish["jain_friendly"]):
            return False
        if preference == "veg" and dish["veg_type"] != "veg":
            return False
        if preference == "eggetarian" and dish["veg_type"] not in ("veg", "egg"):
            return False
    return True

def delivery_eta(dish: dict, restaurant: dict, profile: dict) -> int:
    lat, lng = CITIES[profile["city"]]
    lat = profile.get("lat") if profile.get("lat") is not None else lat
    lng = profile.get("lng") if profile.get("lng") is not None else lng
    a1, a2 = map(math.radians, (lat, restaurant["lat"]))
    dlat = a2 - a1
    dlng = math.radians(restaurant["lng"] - lng)
    a = math.sin(dlat/2)**2 + math.cos(a1)*math.cos(a2)*math.sin(dlng/2)**2
    km = 6371 * 2 * math.asin(min(1, math.sqrt(a)))
    return dish["prep_minutes"] + max(5, math.ceil(km * 1.25 * 60 / 25))

def public_restaurant(r):
    # Prompt-injection defense: free-text restaurant descriptions never enter tool results.
    return {k: v for k, v in r.items() if k != "description"}

def public_dish(d, profile):
    r = RESTAURANTS[d["restaurant_id"]]
    return {**d, "allergens": sorted(effective_allergens(d)),
            "restaurant_name": r["name"], "delivery_eta": delivery_eta(d, r, profile)}

def search(profile, *, query="", cuisine="", city=None, max_price=None, min_rating=None,
           max_eta=None, min_spice=None, max_spice=None, diet=None, veg_type=None, allergens=(),
           restaurant_id=None, limit=10):
    wanted_city = canonical_city(city) if city else profile["city"]
    if wanted_city != profile["city"]:
        return []
    terms = query.casefold().strip().split()
    hits = []
    for d in DISHES.values():
        r = RESTAURANTS[d["restaurant_id"]]
        if not r["is_open"] or r["city"] != wanted_city:
            continue
        if restaurant_id and r["id"] != restaurant_id:
            continue
        if cuisine and cuisine.casefold() not in r["cuisine"].casefold():
            continue
        if veg_type and d["veg_type"] != veg_type:
            continue
        if not allowed(d, profile, allergens, diet):
            continue
        haystack = f'{d["name"]} {r["name"]} {r["cuisine"]}'.casefold()
        if terms and not all(word in haystack for word in terms):
            continue
        if max_price is not None and d["price"] > max_price:
            continue
        if min_rating is not None and r["rating"] < min_rating:
            continue
        if min_spice is not None and d["spice_level"] < min_spice:
            continue
        if max_spice is not None and d["spice_level"] > max_spice:
            continue
        item = public_dish(d, profile)
        if max_eta is not None and item["delivery_eta"] > max_eta:
            continue
        hits.append((item, r))
    hits.sort(key=lambda x: (-x[0]["rating"], x[0]["delivery_eta"], x[0]["price"], x[0]["id"]))
    grouped = {}
    for dish, r in hits:
        if r["id"] not in grouped:
            grouped[r["id"]] = {**public_restaurant(r), "matching_dishes": []}
        if len(grouped[r["id"]]["matching_dishes"]) < 5:
            grouped[r["id"]]["matching_dishes"].append(dish)
    return list(grouped.values())[:limit]
