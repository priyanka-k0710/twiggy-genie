"""Test that a model's proposed parameters cannot weaken explicit constraints."""
import os
import unittest
from unittest.mock import patch
import httpx
from app.agent import gemini_intent, model_calls
from app.intent import parse

class FakeResponse:
    def raise_for_status(self):
        return None
    def json(self):
        return {"candidates":[{"content":{"parts":[{"functionCall":{"name":"interpret_order","args":{
            "action":"find","query":"prawn","quantity":10,"budget":9999,"eta":300,
            "diet":"nonveg","allergens":[],"min_spice":1
        }}}]}}],"usageMetadata":{"promptTokenCount":40,"candidatesTokenCount":20}}


class FakeClient:
    async def __aenter__(self):return self
    async def __aexit__(self,*exc):return False
    async def post(self,*args,**kwargs):return FakeResponse()

class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_preview_constraints_override_model_output(self):
        model_calls.clear()
        fallback=parse("order two spicy vegetarian dosa under 300 in 30 minutes, no peanuts and dairy")
        with patch.dict(os.environ,{"GEMINI_API_KEY":"test-only-placeholder","MODEL_INPUT_USD_PER_M":"0","MODEL_OUTPUT_USD_PER_M":"0"}), patch("app.agent.httpx.AsyncClient",return_value=FakeClient()):
            result,metrics=await gemini_intent("test",fallback)
        self.assertEqual((result.query,result.quantity,result.budget,result.eta,result.diet,result.min_spice),("dosa",2,300,30,"veg",4))
        self.assertEqual(set(result.allergens),{"dairy","peanut"})
        self.assertEqual(metrics["mode"],"gemini")
        self.assertEqual(metrics["cost_usd"],0)
        model_calls.clear()

    async def test_missing_key_uses_rules(self):
        fallback=parse("spicy vegetarian food")
        with patch.dict(os.environ,{"GEMINI_API_KEY":""}):
            result,metrics=await gemini_intent("not sent",fallback)
        self.assertEqual(result,fallback)
        self.assertEqual(metrics["mode"],"rules")

if __name__=="__main__":
    unittest.main()
