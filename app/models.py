"""Validated request shapes shared by HTTP endpoints and the commerce core."""
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from .catalog import canonical_city, normalize_allergen, ALLERGENS

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

class Profile(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: str
    address: str = Field(default="", max_length=300)
    budget: int = Field(default=500, ge=1, le=100000)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def valid_city(cls, value):
        city = canonical_city(value)
        if not city:
            raise ValueError("Choose one of the six supported cities")
        return city

    @field_validator("allergens")
    @classmethod
    def valid_allergens(cls, values):
        normalized = sorted(set(map(normalize_allergen, values)) | ({"peanut"} if any(v.strip().casefold()=="nuts" for v in values) else set()))
        if any(a not in ALLERGENS for a in normalized):
            raise ValueError("Unknown allergen; the dataset cannot verify its safety")
        return normalized

    @model_validator(mode="after")
    def coordinate_pair(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both latitude and longitude")
        return self

class Signup(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=8, max_length=128)
    profile: Profile

class Login(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)

class SearchFilters(BaseModel):
    query: str = Field(default="", max_length=120)
    cuisine: str = Field(default="", max_length=60)
    city: str | None = None
    max_price: int | None = Field(default=None, ge=1, le=100000)
    min_rating: float | None = Field(default=None, ge=0, le=5)
    max_eta: int | None = Field(default=None, ge=1, le=300)
    min_spice: int | None = Field(default=None, ge=1, le=5)
    max_spice: int | None = Field(default=None, ge=1, le=5)
    diet: Diet | None = None
    veg_type: Literal["veg", "egg", "nonveg"] | None = None
    allergens: list[str] = Field(default_factory=list, max_length=20)
    restaurant_id: str | None = Field(default=None, max_length=12)
    limit: int = Field(default=10, ge=1, le=30)

    @field_validator("allergens")
    @classmethod
    def valid_extra_allergens(cls, values):
        return Profile.valid_allergens(values)

class CartChange(BaseModel):
    dish_id: str = Field(pattern=r"^D\d{4}$")
    quantity: int = Field(default=1, ge=0, le=50)
    operation: Literal["add", "set", "remove"] = "add"
    max_total: int | None = Field(default=None, ge=1, le=100000)

class PlaceOrder(BaseModel):
    confirmation_id: str = Field(min_length=16, max_length=128)
    confirm_high_total: bool = False
    confirm_over_budget: bool = False

class Dish(BaseModel):
    id: str
    restaurant_id: str
    restaurant_name: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    delivery_eta: int
    rating: float

class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int

class RestaurantMatch(Restaurant):
    matching_dishes: list[Dish]

class SearchResult(BaseModel):
    restaurants: list[RestaurantMatch]

class MenuResult(BaseModel):
    restaurant: Restaurant
    dishes: list[Dish]

class CartItem(Dish):
    quantity: int
    line_total: int

class CartResult(BaseModel):
    items: list[CartItem]
    total: int
    budget: int
    over_budget: bool
    high_total: bool
    delivery_eta: int

class PreviewResult(CartResult):
    confirmation_id: str
    expires_in_seconds: int
    requires_extra_confirmation: bool

class OrderResult(CartResult):
    order_id: str
    status: Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]
