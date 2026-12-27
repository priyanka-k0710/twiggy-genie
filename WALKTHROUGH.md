# Review and walkthrough checklist

Before using the final submission links, run the app yourself, inspect the code and be able to explain these concepts in your own words. The project is AI-assisted; do not tick the submission declaration until you actually understand the shipped code.

1. **Request path:** React POST /api/chat → FastAPI SSE → parser/state machine → MCP ClientSession → /mcp → token verifier → typed tool → same commerce store as REST.
2. **Why MCP?** An external assistant can use the same tools and authorization as the web chat. MCP standardizes discovery and invocation, not the business rules.
3. **How is data isolated?** Random bearer token hash maps to a user; SQL reads and writes use that user id. Test with two demo profiles and try to view or use the other's order/preview.
4. **Why code-based guardrails?** Model suggestions are not trustworthy. Store validates diet, allergens, city, closed restaurants and explicit hard budgets.
5. **Why confirmation lives in code?** The server creates a random five-minute preview token, binds it to the current cart/profile and user, and consumes it in the transaction. An AI prompt cannot bypass it.
6. **When does Genie ask rather than act?** No concrete preference or unclear cart quantity → one clarification. Matching constraints → add to cart and preview. Only explicit yes with current preview → place; above ₹2,000 or default budget → another yes.
7. **Prompt injection:** Descriptions are omitted from tool results and never used as instructions. Test R007 using the actual dataset name, Dosa Junction 7.
8. **Explain an eval failure:** Some sample intents are inconsistent with the catalogue; use one actual failed ID and inspect the dataset rather than claiming that a nonexistent dish was found. Explain why user safety is more important than a fabricated success.
9. **ETA:** Haversine distance from known coordinates, estimate road distance/travel time and add prep minutes. City centre is the stated fallback for missing coordinates.
10. **Next improvements:** durable managed database, actual address geocoding, verified LLM integration, advanced monitoring and broader multilingual tests.

## What changed after the initial 85% eval?

Six exact first-turn cases were not fulfilled. The upgraded agent still refuses to invent unavailable dishes, but it offers real alternative choices when possible. In five of the six cases, selecting an alternative produced a safe preview; one had no eligible item under its hard budget. The tests retain the strict first-turn score separately. The meaningful engineering change is the consent-based alternative flow and revalidation, not a fabricated percentage.

Try “show vegetarian options under ₹300,” select a card, inspect the cart and tool trace, then add a new allergy restriction and verify that the earlier preview is retired. Try “suggest food for right now” and a short Hinglish request.

## Practical demonstration
- Fresh demo profile in Bengaluru, veg + peanut allergy, budget ₹300.
- Ask “Something spicy under ₹300 in 30 minutes, vegetarian, no peanuts.”
- Expand actual tool trace and inspect total/ETA. No order yet.
- In an account with larger budget, test “make it two” and “swap the paneer for something less spicy” when paneer is in the cart.
- Confirm once for a low total, show order timeline. Ask for “my usual” to re-preview your last Genie order without placing it. For a high total, first yes must ask again.
- External MCP: get a new test token, list eight tools, look up menu/filter, attempt a forged confirmation (must fail).
- Run `scripts/eval_agent.py` yourself. Inspect both successes and failures in the JSON report.
