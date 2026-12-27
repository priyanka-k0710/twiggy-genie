"""SQLite transactions, opaque per-user sessions, and a small commerce service."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from .catalog import DISHES, RESTAURANTS, allowed, public_dish, public_restaurant
from .models import Profile, SearchFilters, CartChange, PlaceOrder
from . import catalog

class DomainError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000).hex()

class Store:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv("DATABASE_PATH", "runtime/twiggy.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, email TEXT UNIQUE, password_hash TEXT, salt TEXT, profile TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tokens (
                    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
                    expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS cart (
                    user_id TEXT NOT NULL REFERENCES users(id), dish_id TEXT NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 50),
                    PRIMARY KEY(user_id,dish_id));
                CREATE TABLE IF NOT EXISTS previews (
                    confirmation_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
                    fingerprint TEXT NOT NULL, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
                    snapshot TEXT NOT NULL, created REAL NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0);
            """)

    @contextmanager
    def db(self, write=False):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def create_token(self, conn, uid):
        token = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO tokens VALUES (?,?,?)", (digest(token), uid, time.time()+7*86400))
        return token

    def new_user(self, profile: Profile, email=None, password=None):
        uid = secrets.token_hex(16)
        salt = secrets.token_bytes(16) if password else None
        hashed = password_hash(password, salt) if password else None
        try:
            with self.db(write=True) as conn:
                conn.execute("INSERT INTO users VALUES (?,?,?,?,?)",
                             (uid, email.lower().strip() if email else None, hashed,
                              salt.hex() if salt else None, profile.model_dump_json()))
                return {"token": self.create_token(conn, uid), "profile": profile.model_dump()}
        except sqlite3.IntegrityError:
            raise DomainError("An account with this email already exists", 409)

    def login(self, email, password):
        with self.db(write=True) as conn:
            user = conn.execute("SELECT * FROM users WHERE email=?", (email.lower().strip(),)).fetchone()
            salt = bytes.fromhex(user["salt"]) if user else bytes(16)
            hashed = password_hash(password, salt)
            if not user or not hmac.compare_digest(hashed, user["password_hash"]):
                raise DomainError("Invalid email or password", 401)
            return {"token": self.create_token(conn, user["id"]), "profile": json.loads(user["profile"])}

    def authenticate(self, token):
        if not token or len(token) > 128:
            raise DomainError("Invalid or missing bearer token", 401)
        with self.db() as conn:
            row = conn.execute("SELECT user_id FROM tokens WHERE token_hash=? AND expires>?",
                               (digest(token), time.time())).fetchone()
        if not row:
            raise DomainError("Invalid or expired bearer token", 401)
        return row["user_id"]

    def profile(self, uid, conn=None):
        if conn is None:
            with self.db() as opened:
                return self.profile(uid, opened)
        row = conn.execute("SELECT profile FROM users WHERE id=?", (uid,)).fetchone()
        if not row:
            raise DomainError("User not found", 401)
        return json.loads(row["profile"])

    def update_profile(self, uid, profile):
        with self.db(write=True) as conn:
            conn.execute("UPDATE users SET profile=? WHERE id=?", (profile.model_dump_json(), uid))
            conn.execute("DELETE FROM previews WHERE user_id=?", (uid,))
            # Remove now-unsafe cart lines rather than allowing stale profile violations.
            for line in conn.execute("SELECT dish_id FROM cart WHERE user_id=?", (uid,)).fetchall():
                dish = DISHES[line["dish_id"]]
                if not allowed(dish, profile.model_dump()) or RESTAURANTS[dish["restaurant_id"]]["city"] != profile.city:
                    conn.execute("DELETE FROM cart WHERE user_id=? AND dish_id=?", (uid, dish["id"]))
        return profile.model_dump()

    def search(self, uid, filters: SearchFilters):
        return {"restaurants": catalog.search(self.profile(uid), **filters.model_dump())}

    def menu(self, uid, restaurant_id):
        r = RESTAURANTS.get(restaurant_id)
        profile = self.profile(uid)
        if not r or r["city"] != profile["city"]:
            raise DomainError("Restaurant not found in your city", 404)
        return {"restaurant": public_restaurant(r),
                "dishes": [public_dish(d, profile) for d in DISHES.values()
                           if d["restaurant_id"] == restaurant_id and allowed(d, profile)]}

    def cart(self, uid, conn=None):
        if conn is None:
            with self.db() as opened:
                return self.cart(uid, opened)
        profile = self.profile(uid, conn)
        items = []
        rows = conn.execute("SELECT * FROM cart WHERE user_id=? ORDER BY dish_id", (uid,))
        for row in rows:
            item = public_dish(DISHES[row["dish_id"]], profile)
            items.append({**item, "quantity": row["quantity"],
                          "line_total": row["quantity"]*item["price"]})
        total = sum(i["line_total"] for i in items)
        return {"items": items, "total": total, "budget": profile["budget"],
                "over_budget": total > profile["budget"], "high_total": total > 2000,
                "delivery_eta": max((i["delivery_eta"] for i in items), default=0)}

    def validate_dish(self, dish, profile):
        r = RESTAURANTS[dish["restaurant_id"]]
        if r["city"] != profile["city"]:
            raise DomainError("Restaurant is in a different city")
        if not r["is_open"]:
            raise DomainError("Restaurant is closed")
        if not allowed(dish, profile):
            raise DomainError("Dish conflicts with your diet or allergens")

    def change_cart(self, uid, change: CartChange):
        dish = DISHES.get(change.dish_id)
        if not dish:
            raise DomainError("Dish not found", 404)
        with self.db(write=True) as conn:
            profile = self.profile(uid, conn)
            row = conn.execute("SELECT quantity FROM cart WHERE user_id=? AND dish_id=?",
                               (uid, dish["id"])).fetchone()
            qty = change.quantity + (row["quantity"] if row else 0) if change.operation == "add" else change.quantity
            if change.operation == "remove":
                qty = 0
            if qty > 50:
                raise DomainError("Maximum quantity is 50")
            if qty:
                self.validate_dish(dish, profile)
                conn.execute("INSERT INTO cart VALUES (?,?,?) ON CONFLICT(user_id,dish_id) DO UPDATE SET quantity=excluded.quantity",
                             (uid, dish["id"], qty))
            else:
                conn.execute("DELETE FROM cart WHERE user_id=? AND dish_id=?", (uid, dish["id"]))
            result = self.cart(uid, conn)
            if change.max_total is not None and result["total"] > change.max_total:
                raise DomainError("Cart would exceed the requested budget")
            conn.execute("DELETE FROM previews WHERE user_id=?", (uid,))
            return result

    def validated_cart(self, uid, conn):
        cart = self.cart(uid, conn)
        if not cart["items"]:
            raise DomainError("Cart is empty")
        profile = self.profile(uid, conn)
        for item in cart["items"]:
            self.validate_dish(DISHES[item["id"]], profile)
        return cart

    def fingerprint(self, cart, profile):
        return digest(json.dumps({"items": [(i["id"], i["quantity"], i["price"]) for i in cart["items"]],
                                  "profile": profile}, sort_keys=True))

    def invalidate_preview(self, uid):
        with self.db(write=True) as conn:
            conn.execute("DELETE FROM previews WHERE user_id=?", (uid,))

    def preview(self, uid):
        with self.db(write=True) as conn:
            cart = self.validated_cart(uid, conn)
            confirmation = secrets.token_urlsafe(24)
            expires = time.time() + 300
            conn.execute("DELETE FROM previews WHERE user_id=?", (uid,))
            conn.execute("INSERT INTO previews VALUES (?,?,?,?)", (digest(confirmation), uid,
                         self.fingerprint(cart, self.profile(uid, conn)), expires))
            return {**cart, "confirmation_id": confirmation, "expires_in_seconds": 300,
                    "requires_extra_confirmation": cart["high_total"] or cart["over_budget"]}

    def place(self, uid, request: PlaceOrder):
        with self.db(write=True) as conn:
            row = conn.execute("SELECT * FROM previews WHERE confirmation_hash=? AND user_id=? AND expires>?",
                               (digest(request.confirmation_id), uid, time.time())).fetchone()
            if not row:
                raise DomainError("Valid unexpired confirmation_id required; preview the cart again", 409)
            cart = self.validated_cart(uid, conn)
            if row["fingerprint"] != self.fingerprint(cart, self.profile(uid, conn)):
                raise DomainError("Cart or profile changed; preview again", 409)
            if cart["high_total"] and not request.confirm_high_total:
                raise DomainError("Explicit second confirmation required for orders above ₹2,000", 409)
            if cart["over_budget"] and not request.confirm_over_budget:
                raise DomainError("Explicit budget override confirmation required", 409)
            oid = "O" + secrets.token_hex(8).upper()
            conn.execute("INSERT INTO orders VALUES (?,?,?,?,0)", (oid, uid, json.dumps(cart), time.time()))
            conn.execute("DELETE FROM previews WHERE user_id=?", (uid,))
            conn.execute("DELETE FROM cart WHERE user_id=?", (uid,))
            return {"order_id": oid, "status": "PLACED", **cart}

    @staticmethod
    def status(created, cancelled):
        if cancelled:
            return "CANCELLED"
        elapsed = time.time() - created
        if elapsed < 15: return "PLACED"
        if elapsed < 35: return "ACCEPTED"
        if elapsed < 60: return "PREPARING"
        if elapsed < 90: return "OUT_FOR_DELIVERY"
        return "DELIVERED"

    def track(self, uid, order_id):
        with self.db() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, uid)).fetchone()
            if not row:
                raise DomainError("Order not found", 404)
            return {"order_id": order_id, "status": self.status(row["created"], row["cancelled"]),
                    **json.loads(row["snapshot"])}

    def cancel(self, uid, order_id):
        with self.db(write=True) as conn:
            row = conn.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, uid)).fetchone()
            if not row:
                raise DomainError("Order not found", 404)
            if self.status(row["created"], row["cancelled"]) not in ("PLACED", "ACCEPTED", "CANCELLED"):
                raise DomainError("Order can no longer be cancelled", 409)
            conn.execute("UPDATE orders SET cancelled=1 WHERE id=? AND user_id=?", (order_id, uid))
        return self.track(uid, order_id)
