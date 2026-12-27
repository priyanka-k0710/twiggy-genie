import unittest
import tempfile
from pathlib import Path
from app.models import Profile, SearchFilters, CartChange, PlaceOrder
from app.store import Store, DomainError
from app.catalog import DISHES, RESTAURANTS, allowed

class CommerceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "test.sqlite3")
        self.profile = Profile(city="Bengaluru", diet="veg", allergens=["peanut"], budget=500)
        self.uid = self.store.authenticate(self.store.new_user(self.profile)["token"])
        self.other = self.store.authenticate(self.store.new_user(self.profile)["token"])
        self.safe = next(d for d in DISHES.values() if allowed(d, self.profile.model_dump()) and
                         RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru" and
                         RESTAURANTS[d["restaurant_id"]]["is_open"] and d["price"] < 500)

    def tearDown(self):
        self.temp.cleanup()

    def add(self, quantity=1):
        return self.store.change_cart(self.uid, CartChange(dish_id=self.safe["id"], quantity=quantity))

    def test_search_filters(self):
        hits = self.store.search(self.uid, SearchFilters(max_price=300, max_eta=30, min_spice=4))["restaurants"]
        self.assertTrue(hits)
        for r in hits:
            self.assertNotIn("description", r)
            for d in r["matching_dishes"]:
                self.assertNotIn("peanut", d["allergens"])
                self.assertLessEqual(d["price"], 300)
                self.assertLessEqual(d["delivery_eta"], 30)
                self.assertEqual(d["veg_type"], "veg")
                self.assertGreaterEqual(d["spice_level"], 4)

    def test_user_isolation_and_confirmation(self):
        self.add()
        self.assertEqual(self.store.cart(self.other)["total"], 0)
        preview = self.store.preview(self.uid)
        request = PlaceOrder(confirmation_id=preview["confirmation_id"])
        with self.assertRaises(DomainError):
            self.store.place(self.other, request)
        order = self.store.place(self.uid, request)
        with self.assertRaises(DomainError):
            self.store.track(self.other, order["order_id"])
        with self.assertRaises(DomainError):
            self.store.place(self.uid, request)
        self.assertEqual(self.store.cancel(self.uid, order["order_id"])["status"], "CANCELLED")

    def test_preview_invalidated_by_cart_edit(self):
        self.add()
        preview = self.store.preview(self.uid)
        self.add()
        with self.assertRaises(DomainError):
            self.store.place(self.uid, PlaceOrder(confirmation_id=preview["confirmation_id"]))

    def test_explicit_preview_invalidation(self):
        self.add()
        preview=self.store.preview(self.uid)
        self.store.invalidate_preview(self.uid)
        with self.assertRaises(DomainError):
            self.store.place(self.uid,PlaceOrder(confirmation_id=preview["confirmation_id"]))

    def test_expired_preview(self):
        self.add()
        preview = self.store.preview(self.uid)
        with self.store.db(write=True) as conn:
            conn.execute("UPDATE previews SET expires=0")
        with self.assertRaises(DomainError):
            self.store.place(self.uid, PlaceOrder(confirmation_id=preview["confirmation_id"]))

    def test_high_total_requires_second_confirmation(self):
        self.add(50)
        preview = self.store.preview(self.uid)
        self.assertTrue(preview["high_total"])
        with self.assertRaises(DomainError):
            self.store.place(self.uid, PlaceOrder(confirmation_id=preview["confirmation_id"]))
        order = self.store.place(self.uid, PlaceOrder(confirmation_id=preview["confirmation_id"],
                                                      confirm_high_total=True, confirm_over_budget=True))
        self.assertEqual(order["status"], "PLACED")

    def test_hard_budget_rollback(self):
        with self.assertRaises(DomainError):
            self.store.change_cart(self.uid, CartChange(dish_id=self.safe["id"], max_total=1))
        self.assertEqual(self.store.cart(self.uid)["total"], 0)

    def test_unsafe_dish_and_closed_restaurant(self):
        bad = next(d for d in DISHES.values() if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
                   and RESTAURANTS[d["restaurant_id"]]["is_open"] and not allowed(d, self.profile.model_dump()))
        closed = next(d for d in DISHES.values() if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
                   and not RESTAURANTS[d["restaurant_id"]]["is_open"] and allowed(d, self.profile.model_dump()))
        for dish in (bad, closed):
            with self.assertRaises(DomainError):
                self.store.change_cart(self.uid, CartChange(dish_id=dish["id"]))
        self.assertEqual(self.store.cart(self.uid)["total"], 0)

    def test_password_auth(self):
        entry = self.store.new_user(self.profile, "test@example.org", "test-password")
        login = self.store.login("test@example.org", "test-password")
        self.assertEqual(self.store.authenticate(entry["token"]), self.store.authenticate(login["token"]))
        with self.assertRaises(DomainError):
            self.store.login("test@example.org", "wrong-password")

if __name__ == "__main__":
    unittest.main()
