# Twiggy Genie 🍽️

A simulated food-ordering assistant built for India AI Open, Round 2. Genie turns a natural-language request into a safe cart using the same authenticated **Model Context Protocol (MCP)** tools available to external AI assistants. It previews the order, waits for explicit confirmation, and shows a simulated delivery timeline. No payments are taken and no real food is ordered.

**Live demo:** [https://twiggy-genie-priyanka.onrender.com/](https://twiggy-genie-priyanka.onrender.com/) · [REST docs](https://twiggy-genie-priyanka.onrender.com/docs) · MCP endpoint: `https://twiggy-genie-priyanka.onrender.com/mcp`.

## Quick demo

1. Open the [live web application](https://twiggy-genie-priyanka.onrender.com/) (local address: http://localhost:8000).
2. Choose **Quick demo**, the Bengaluru vegetarian profile, peanut allergy, ₹300 budget, then **Start safe demo**.
3. Click **Spicy & affordable**. Expand **MCP tools** to see the actual tool calls. Read the dish, price and ETA.
4. Click **Yes, confirm** only if you want to simulate an order. The cart clears and the order status updates via server-sent events.

For a multi-turn demonstration, create a fresh profile with budget ₹1,000, ask for spicy food under ₹600, then say “make it two.” Genie re-previews the edited cart. Say “no” to leave the cart without ordering.

## Submission upgrade (27 Dec evening)

- **Interactive discovery:** choose from real catalogue cards showing quantity, price, ETA, rating, spice, diet and listed allergens. A missing exact dish/restaurant now offers safe alternatives, never silently substitutes or orders one.
- **Safer multi-turn guardrails:** compound allergy exclusions, unknown allergens blocked, explicit diet/budget/ETA carried across follow-ups, and any new food request retires a previous pending confirmation. A separate choice is required before previewing an alternative.
- **Better demo:** optional delivery coordinates in profile, quick clear/repeat/cancel actions, common Hinglish prompts and time-of-day recommendations using India time. Example: “Mujhe teekha shakahari kuch 300 se kam, bina moongfali.”
- **Provider integration:** optional Gemini function calling, visible provider trace, hourly/daily usage cap, no key in code, fail-safe rules fallback. The model interprets intent; only authenticated MCP tools and server-side confirmation state mutate the cart/order.
- 16 unit tests (including a mocked provider response that attempts to weaken hard constraints), plus actual MCP, adversarial chat, responsive browser and recovery tests. The mock test is not evidence of a live Gemini call.

### Provider setup verification

The deployed agent supports Google Gemini GenerateContent function calling with configurable free-tier model selection (Flash-Lite default; the hosted environment currently selects Gemini Helium). The API key is stored only in the hosting environment. Both model requests returned HTTP 503 on Dec 27; the app correctly continued through the same remote MCP tools, produced a ₹272 vegetarian cart with no peanuts, estimated 20-minute ETA and required confirmation. A provider cooldown avoids repeated slow failures. The strict hosted evaluation figures below are rules-only; model availability and actual usage must be tested separately.

### Honest evaluation comparison

**Upgraded hosted verification (27 Dec):** 34/40 strict first-turn successes (85%), **zero constraint violations**, 4.10 average MCP calls, 1,819.0 ms measured mean latency, $0 external model cost in rules-only mode. On a separate recovery run, 5/6 initial unavailable-item tasks reached a safe preview after explicit alternative selection; 0 violations. All eight remote MCP tools, multi-turn guards, Hinglish and actual browser selection were verified on the deployed version.

[Hosted upgrade 40-intent report](live_eval_results_v2.json) · [Hosted alternative recovery report](live_recovery_results_v2.json).

The original **strict first-turn** score remains 34/40 (85%) with **zero constraint violations** in the verified local upgrade run. It does not award exact-match credit for substitute items. Five of the six previously unsuccessful tasks can now recover a safe cart preview when a user explicitly chooses an alternative; one still has no safe option under the requested budget. This separate follow-up metric does not alter the exact-match score.

- [Upgrade local 40-intent results](v2_local_eval_results.json)
- [Consent-based alternative recovery results](recovery_results.json)
- [Initial hosted baseline results](live_eval_results.json)

## Stack

React + Vite + CSS, FastAPI, official Python MCP SDK (Streamable HTTP), SQLite, Python rules and optional Gemini function calling. The catalogue uses all original 120 restaurant and 3,000 dish IDs from the official competition dataset. The large dish JSON is gzip-compressed in Git with its original contents intact. See [ARCHITECTURE.md](ARCHITECTURE.md).

## Local setup

Python 3.12 and Node.js 22+ are recommended.

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd web
npm ci
npm run build
cd ..
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The site is at http://localhost:8000, REST docs at http://localhost:8000/docs, health at /health. You can also use `cd web && npm run dev` while FastAPI runs on port 8000.

Environment variable examples: [.env.example](.env.example). Set them through your shell or hosting dashboard (`.env` is not automatically loaded by the Python entrypoint). Never commit real provider keys. Without a provider key Genie uses transparent deterministic language rules; with `GEMINI_API_KEY`, it can request structured Gemini function calls. `GEMINI_MODEL` is configurable, with a usage cap and timeout; provider calls are optional and not required for remote MCP access. Do not enter sensitive information into the public demo; when Gemini is enabled, food-ordering chat text may be sent to Google. No provider key was available for the initial verified local tests. The hosted service now has a securely configured Gemini key; actual API requests were exercised, but Google endpoint requests returned HTTP 503 or timed out on Dec 27. The code retains a bounded cooldown and the tested deterministic fallback. No successful live Gemini inference is claimed until a real function-call response is verified.

No shared test password is needed: Quick demo creates a fresh anonymous profile and token. To test account authentication, use **Sign up** with a fictional unique email and locally chosen password, then **Log in**. The app does not send email or verify email ownership for this demo.

## MCP contract and external client

Required test token endpoint:

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":300}'
```

Response includes `token`, with a different user and isolated cart each call. Supply the token as `Authorization: Bearer <token>`. Tokens expire after seven days; create a fresh one for independent tests. Do not commit tokens.

- Endpoint: `/mcp`, Streamable HTTP, authenticated.
- Eight typed tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- `search_restaurants`: filters include query, cuisine, city, max_price, min_rating, max_eta, min_spice, max_spice, diet, veg_type, allergens, restaurant_id, limit. Returned restaurants contain matching safe dishes.
- `add_to_cart`: dish_id, quantity (1 by default), operation (`add`, `set`, `remove`), optional max_total (strict hard budget).
- Preview returns a randomly generated single-use confirmation ID that expires after five minutes. It is bound to a user, current cart and profile fingerprint; changing any invalidates it. Orders above ₹2,000 or the default profile budget require explicit additional confirmation flags when placed. External MCP clients must only set those flags after asking the human. Genie enforces a separate second yes in its own chat.
- The tool catalogue shows JSON input and output schemas; turn traces are real MCP call results, not fabricated.

Run the official Python SDK client as a reproducible protocol smoke test:

```bash
# Terminal 1: run the app as above on 8000
# Terminal 2: set BASE_URL=http://127.0.0.1:8000 in your shell
python scripts/mcp_smoke.py
```

In MCP Inspector, choose **Streamable HTTP**, provide the complete URL including /mcp and a bearer Authorization header obtained from the test token endpoint. In an MCP client that accepts JSON configs for HTTP servers, for example Cursor, use a configuration like:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
      "headers": {"Authorization": "Bearer YOUR_TEST_TOKEN"}
    }
  }
}
```

For hosted review replace localhost with the live URL. The actual SDK client smoke test validates handshake, tool listing, typed results, unauthenticated rejection, invalid confirmation rejection, cart, placement, tracking and cancellation. GUI Inspector/Cursor verification is not claimed until performed.

## Feature status

| Requirement | Implementation |
| --- | --- |
| M1 | Signup/login, PBKDF2 password hashes, opaque per-user bearer tokens, address/diet/allergy/budget profile, isolated cart and orders. |
| M2 | Official data, filters, menu, cart, price and estimated travel+prep ETA, simulated status lifecycle, closed restaurant rejection. |
| M3 | Official MCP SDK, authenticated /mcp Streamable HTTP, eight typed tools, transactional confirmation. |
| M4 | Natural-language rules and optional Gemini function calling, stateful follow-ups, clarification, cart preview before ordering. Initial verified fallback is not an LLM. |
| M5 | Backend diet/allergy checks, explicit requested budget cap, second yes above ₹2,000/default budget, description fields omitted from tool data. |
| M6 | Reproducible script evaluating all 40 sample intents against the actual chat API. |
| G1 | SSE chat text and readable real tool traces (text streaming is app-generated, not provider token streaming). |
| G2 | Repeat your last Genie order (“my usual” / “order again”) after current safety checks and fresh preview. Current context and last order ID retained; not a predictive recommendation engine. |
| G3 | SSE order status events into chat. |
| Bonus | Browser speech input/output where supported; no guarantee across browsers. Common Hinglish constraint phrases and time-of-day suggestions are supported. No shared group ordering or weather feature. |

## Tests and evaluation

**Initial verified hosted run (27 Dec 2026):** 34/40 (85%) task success, zero constraint violations, 3.67 average tool calls, 2,073.3 ms average latency, $0 model cost in rules-only mode. [Live evaluation details](live_eval_results.json). The public HTTPS demo was also verified using the official MCP SDK client and browser: all eight required tools, rejection of invalid confirmation, profile isolation logic, multi-turn edits, double confirmation above ₹2,000, order placement/tracking, and cancellation. Local and hosted metrics are distinct; no live Gemini results are claimed.

```bash
python -m unittest discover -s tests -v
# With the server running and BASE_URL=http://127.0.0.1:8000:
python scripts/mcp_smoke.py
python scripts/chat_smoke.py
python scripts/adversarial_smoke.py
python scripts/eval_agent.py
python scripts/eval_recovery.py
```

Latest measured local rules-only run: **34/40 (85.0%) task success, 0 constraint violations, 3.67 average tool calls, 522.3 ms average latency, $0.00 LLM cost**. See [eval_results.json](eval_results.json) for the complete measured results. The eval starts a fresh user for each request, evaluates cart constraints and previews, and checks the first confirmation for above-₹2,000 carts if present. A task must produce a safe actionable preview when expected rather than treating empty carts as success. Refusal is appropriate when no safe matching dish exists. Some challenge intents request items not present in the specified city (for example, paneer biryani in Pune) or a restaurant name that does not match its dataset entry. These are recorded as failed task outcomes, not silently replaced or counted as successful. The tests separately cover the true high-total and R007 injected-description cases.

The rules-only run has no LLM cost; provider-enabled run costs are unknown unless current model rates are configured. Latency includes local tool execution and chat streaming. No production-scale benchmarks are claimed.

## Deployment

The multi-stage Dockerfile serves the React build and API from a single origin. Use a Docker web service with /health as the health check; the app reads the host-provided PORT and RENDER_EXTERNAL_URL. The free-hosted demo may cold-start and uses an ephemeral SQLite database: **users, carts and orders can reset on a service restart**. For sustained real usage, replace SQLite with managed durable PostgreSQL and add distributed rate limiting, email verification, observability and a proper delivery/payment integration. This is a simulation, not a production ordering service.

## AI usage and review log

- 27 Dec 2026: ChatGPT Dot assisted with design, coding a working prototype, UI, tests, documentation and troubleshooting. The supplied challenge dataset is used as provided.
- The project is a solo AI-assisted build workflow, not an independently hand-written implementation. The entrant must review, run, modify as needed and understand the shipped code before making the submission's authorship/understanding declaration. Do not represent unverified features or AI-generated work as unaided work.
- 27 Dec evening: AI-assisted upgrade addressed safe alternative recovery, compound and unknown allergies, stale confirmation, menu cards, coordinates, Hinglish and time-of-day recommendations; the new tests and evidence are documented above.
- Initial test runs use deterministic rules. Gemini function calling is an optional configured integration; its live behavior must be separately verified with an authorized provider key if enabled.
