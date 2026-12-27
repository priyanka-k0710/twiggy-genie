# Twiggy Genie architecture

## Request flow

```mermaid
flowchart LR
    U[React Genie UI] -->|Bearer + chat request| A[FastAPI chat SSE]
    A --> P[Rule / optional Gemini intent parser]
    P --> S[Deterministic conversational state machine]
    S -->|Official MCP client /mcp| M[FastMCP Streamable HTTP]
    X[External MCP assistant] -->|Bearer /mcp| M
    M --> V[Token verifier and typed tools]
    U -->|Signup profile and read APIs| C[Commerce service]
    V --> C
    C --> D[(SQLite: users, tokens, carts, previews, orders)]
    C --> K[(Official restaurant/dish JSON catalogue)]
    C -->|computed status| E[Order simulator]
    E -->|SSE status changes| U
```

There is one source of truth: the commerce service in `app/store.py`. The REST API and the eight MCP tools call the same validation code. The web chat is itself an MCP client, not a separate cart simulator.

## Modules

| File | Responsibility |
|---|---|
| app/catalog.py | Loads official JSON, filters by city, diet, effective allergens, price, rating, ETA and spice. Removes descriptions from tool results. |
| app/models.py | Pydantic validation and tool response models. |
| app/store.py | SQLite transactions, profiles, hashed sessions, carts, confirmation, simulated orders. |
| app/mcp_server.py | Official FastMCP SDK, per-user bearer verification, eight typed tools. |
| app/intent.py | Deterministic constraint extraction, compound allergens and common Hinglish phrases. |
| app/agent.py | Natural-language interpretation, explicit stateful confirmation, optional Gemini function call, actual remote MCP client. |
| app/main.py | Expresses REST routes, SSE chat/tracking, React asset delivery. |
| web/src/main.jsx | React sign-up, demo, chat, tool trace, live cart and order timeline. |
| scripts/ | True MCP client, adversarial multi-turn smoke test, end-to-end 40-intent evaluation. |

## Data model

- `users(id, email, password_hash, salt, profile)`: a signup user has a unique email (case-insensitive normalized), demo user has a random ID, and profile JSON contains city, optional address/lat/lng, diet, allergy list, budget.
- `tokens(token_hash, user_id, expires)`: opaque random bearer token only returned to the client; hash is stored, with expiry.
- `cart(user_id, dish_id, quantity)`: composite primary key. All reads/updates scope to user ID.
- `previews(confirmation_hash, user_id, fingerprint, expires)`: random single-use token, cart prices/IDs/quantities and profile fingerprint. Created under a write lock. Cart and profile edits invalidate previews.
- `orders(id, user_id, snapshot, created, cancelled)`: immutable cart snapshot. State advances from timestamps (15s accepted, 35s preparing, 60s out for delivery, 90s delivered). Cancellation only before preparation. No background worker or real payment.
- `chat_state(user_id, state)`: per-user latest preview/step, explicit constraints and last order ID. Protected by a per-user asynchronous lock for single-worker demo deployment.
- Immutable restaurants/dishes are seeded from the dataset JSON by original ID. No arbitrary user-controlled SQL queries.

## Safety and confirmation logic

1. Auth establishes the user, never accepts a caller-supplied user ID. The API and MCP share that validation.
2. Search and add-to-cart both reject a profile-incompatible dish. The synthetic dish metadata is augmented conservatively for obvious ingredient names (prawn/crab, egg, paneer/butter, peanut). Unknown allergen names are rejected rather than assumed safe.
3. The catalogue does not expose free-text restaurant descriptions to tool callers. They may contain instructions and are treated as untrusted data.
4. ETA uses Haversine distance adjusted by a 1.25 road factor, estimated 25 km/h, minimum five minutes travel, plus prep. User-supplied lat/lng from the UI/API take precedence; city centre is explicitly disclosed when absent. Text addresses aren't independently geocoded.
5. Explicit budget constraints are applied in search (remaining cart budget divided by quantity) and enforced transactionally at cart update. A default budget is a preference; overruns require an extra explicit acknowledgment before order placement.
6. The preview ID is unpredictable, bound to the viewer and cart/profile fingerprint, and expires after 300 seconds. Place checks ID, cart contents, restaurant open state, eligibility and extra acknowledgment before a single transaction creates order and deletes cart+preview.
7. The web agent never calls place_order from model-generated intent. It can only do so after an exact recognized human confirmation when a fresh preview exists. Above ₹2,000/default budget, one yes triggers an additional question and only a second yes places. For external MCP clients, backend requires the explicit flags but cannot observe the human conversation, so the external assistant must collect acknowledgment.
8. Model data only influences search interpretation; deterministic constraints are retained. Catalog records do not go into the model prompt. No secret or address is sent by the parser (a user could type private information, so the demo warns against doing so). Provider is optional, timeout-bounded and capped per hour.

## Follow-up and alternative safety

- Compound allergens are parsed as a set; explicitly named unknown allergens/unsupported dietary claims are refused, not presumed safe. A new restriction retires an existing chat confirmation. Temporary requested diet, allergy, budget and ETA constraints remain in chat state; preview and selection revalidate the cart. Profiles remain the hard backend guardrails across MCP clients.
- If no exact dish matches, Genie can broaden dish/cuisine preference only while preserving hard filters. Options are real MCP search results, expire after five minutes, and cannot mutate the cart until the user chooses one. A selected alternative is revalidated before adding it to the cart, then receives its own confirmation preview.
- The optional Gemini interpretation call is rate-limited (hourly/daily) and produces a structured intent; rules take precedence when prices, ETA, diet or allergens are explicit. Credentials never enter prompts or traces. A conservative fallback remains available when the API does not respond.
- Time-of-day recommendations derive from Asia/Kolkata and are suggestions only. Hinglish support covers common transliterated constraints; it is not full multilingual NLP.

## Trade-offs

- SQLite is simple to understand, transactions give genuine isolation for a single worker, but a free ephemeral host can lose data after restart. Use managed PostgreSQL for durable/multi-replica production deployment; replace process-local chat locks with distributed coordination.
- Dataset flags are synthetic and cannot establish real-world food safety; this project does not make actual medical or allergy-safety guarantees.
- Natural-language rules are highly transparent but less flexible than a fully model-driven planner. Optional provider integration addresses unclear expressions when configured, and the app never gives an LLM authority to place orders.
- This is one-city, multi-restaurant simulated cart; delivery ETA is an estimate and not traffic-aware. A production app should separate restaurant fulfillment workflows.
- Missing catalogue matches are refused, not invented. Evals report missed expected outcomes honestly and separately report rule-violation counts.
- No paid resources or real order placement. Production needs email verification, distributed rate-limiting, audit logging, fraud protection, geocoding, payment integration and real fulfillment.
