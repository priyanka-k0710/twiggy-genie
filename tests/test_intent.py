import unittest
from app.intent import parse
from app.models import Profile

class IntentTests(unittest.TestCase):
    def test_order_independent_budget_eta(self):
        p=parse("within 30 minutes under ₹300, vegetarian")
        self.assertEqual((p.budget,p.eta,p.diet),(300,30,"veg"))

    def test_multiple_allergens(self):
        p=parse("No peanuts and dairy; allergic to soy")
        self.assertEqual(set(p.allergens),{"peanut","dairy","soy"})
        self.assertFalse(p.unsupported)

    def test_unknown_allergen_refuse(self):
        self.assertTrue(parse("I am allergic to sesame, vegetarian").unsupported)
        self.assertTrue(parse("spicy no sesame under 300").unsupported)
        self.assertTrue(parse("vegan meal").unsupported)

    def test_mild_and_ambiguous_nuts(self):
        self.assertEqual(parse("not too spicy").max_spice,2)
        self.assertEqual(set(Profile(city="Delhi",allergens=["nuts"]).allergens),{"peanut","tree_nut"})

    def test_hinglish(self):
        p=parse("mujhe teekha shakahari kuch 300 se kam 30 minute mein bina moongfali aur doodh")
        self.assertEqual((p.budget,p.eta,p.diet,p.min_spice),(300,30,"veg",4))
        self.assertEqual(set(p.allergens),{"peanut","dairy"})
        self.assertFalse(p.unsupported)

if __name__ == "__main__":
    unittest.main()
