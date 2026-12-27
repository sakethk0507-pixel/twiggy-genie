# Twiggy Genie — Order Food from Any AI Assistant Using MCP

Twiggy Genie exposes a production-grade food-commerce backend (`FastAPI` + `SQLAlchemy 2.x` + `PostgreSQL`) and a **Streamable HTTP MCP server** mounted at `/mcp`, allowing external AI assistants to search restaurants, inspect menus, manage isolated user carts, preview orders, and place/track/cancel orders safely.

## Live Deployment

| Service | URL |
| :--- | :--- |
| **Web App (Vercel)** | https://twiggy-genie-phi-eosin.vercel.app |
| **Commerce API (Render)** | https://twiggy-genie-api-kw2h.onrender.com |
| **Interactive API Docs (Swagger)** | https://twiggy-genie-api-kw2h.onrender.com/docs |
| **Health / DB Health** | https://twiggy-genie-api-kw2h.onrender.com/health · https://twiggy-genie-api-kw2h.onrender.com/health/db |
| **MCP Endpoint (Streamable HTTP)** | `https://twiggy-genie-api-kw2h.onrender.com/mcp` *(requires `Authorization: Bearer <JWT>`)* |

- **Verified status:** `117/117` backend pytest tests passing (SQLite + PostgreSQL), Next.js production build clean, `25/26` live Gemini intent evaluation (`gemini-3.5-flash-lite`), and full live E2E verification (120 restaurants, 25 dishes/restaurant, CORS, signup, 8 MCP tools, and streaming Gemini chat).
- **Note:** Render free-tier web services sleep when idle (first request after sleep takes ~30–60s). Production mode automatically disables `POST /api/eval/token` and `POST /api/orders/{id}/advance` (`403 Forbidden`).
- **Architecture & trade-offs:** See [ARCHITECTURE.md](ARCHITECTURE.md) for system diagrams, ER data model, and engineering decisions.

## Test Logins & Evaluation Accounts

No hardcoded default passwords or pre-seeded user accounts are committed to the repository.

- **Live Web App (https://twiggy-genie-phi-eosin.vercel.app):** Create any test account via the **Sign up** tab (`email`, `password` ≥ 8 chars with upper/lower/digit/symbol, `name`, optional `city`). After signing in:
  1. Open **Profile** to set `diet` (`veg`, `jain`, `eggetarian`, `nonveg`), `allergens`, `city`, and `default_budget`.
  2. Add at least one **delivery address** (required before `preview_order`).
  3. Chat with **Genie** (e.g., *"Find a spicy peanut-free veg dish in Bengaluru under 300"*).
- **Local Dev / Evaluation Harness (`POST /api/eval/token`):** Only enabled when `APP_ENV != production` and `ENABLE_EVAL_TOKEN_ENDPOINT=true`. Each request creates an isolated user profile + cart and returns a fresh JWT bearer token (always returns `403` in production).

## Feature Status

| Area | Status | Details |
| :--- | :--- | :--- |
| Auth & user profiles | Complete | Argon2id password hashing, JWT (`iss`/`aud`/`exp`/`type="access"`), 4 diets, 7 allergen exclusions, nullable profile city (`0002`), row-locked default address |
| Restaurant & menu discovery | Complete | SQL filtering, real-time `open_hours` evaluation (incl. overnight `18:00-02:00` IST) before pagination, `spice_level` `0..5`, duplicate dish names supported |
| Dataset seeding | Complete | Idempotent CLI (`app.cli.seed`) importing `120` restaurants (`R001`–`R120`) and `3,000` dishes (`D0001`–`D3000`); source files untouched |
| Cart & dietary enforcement | Complete | Single-restaurant cart, server-side diet/allergen/availability checks, version bump on every mutation |
| Order confirmation & lifecycle | Complete | Lossless coordinate SHA-256 snapshot, server-enforced 2-step `> ₹2,000` challenge, transactional `FOR UPDATE` single-use placement, cancellation restricted to `PLACED`/`ACCEPTED` |
| MCP Streamable HTTP server (`/mcp`) | Complete | `mcp==1.30.0`, `stateless_http=True`, per-request JWT auth, exact 8 tools, exact-host DNS rebinding protection |
| Genie AI Agent (`POST /api/agent/chat`) | Complete | Provider-independent `LLMProvider`, `google-genai` (`gemini-3.5-flash-lite`), SSE streaming, deterministic confirmation-turn guard, `thought_signature` round-trip, bounded `429` retries |
| Next.js Web App | Complete | Next.js 15 / React 19 / TypeScript / Tailwind CSS v4, deployed live on Vercel |
| Intent evaluation harness | Complete | `25/26` passed (`96.2%`) live on `gemini-3.5-flash-lite` + MCP + PostgreSQL (`app.cli.evaluate`) |
| Production deployment | Complete | Live on Vercel + Render Docker + PostgreSQL 18; `117/117` backend pytest green |
| GUI MCP clients (Claude Desktop / Cursor / Inspector) | Documented | Config snippets provided; verified programmatically via official Python `mcp` SDK `ClientSession` over live HTTP (not interactively launched in desktop GUIs) |

## AI Usage Log

- **Development assistance:** Used Google Antigravity (AI coding assistant) incrementally across Phases 1–8 for architecture design, scaffolding, unit/integration test generation, security auditing, production deployment config (`Dockerfile`, `render.yaml`, `vercel.json`), and documentation. Every phase was reviewed, tested locally against SQLite and PostgreSQL, and verified live before pushing.
- **Runtime AI model:** Google Gemini (`gemini-3.5-flash-lite` via `google-genai`) powers natural-language reasoning and structured tool selection inside `POST /api/agent/chat`. All business rules (dietary filtering, allergen exclusion, pricing, availability, confirmation integrity, and ownership isolation) are enforced deterministically by the backend and PostgreSQL, never delegated to the LLM.
- **Key issues caught by live testing & auditing:**
  - Gemini 3.5 multi-turn function calling requires echoing `thought_signature` on `function_call` parts (fixed in `backend/app/agent/llm_provider.py`).
  - Live eval intent #01 caught Gemini chaining `preview_order` → `place_order` in one turn (added deterministic confirmation-turn guard in `backend/app/agent/orchestrator.py` and tightened `prompts.py`).
  - Audit fixes closed `is_open` static-flag filtering, added full delivery address + lossless coordinate serialization to the SHA-256 snapshot, and enforced a two-step server challenge above `₹2,000.00`.
  - FastMCP `TransportSecurityMiddleware` rejects leading wildcards (`*.onrender.com`), so `backend/start.sh` appends the exact `RENDER_EXTERNAL_HOSTNAME`.
  - Live free-tier Gemini `429` throttling prompted bounded retry-with-backoff in `GeminiLLMProvider`.

## Architecture

```text
MCP Client (Claude Desktop / Cursor / MCP Inspector / SDK)
        │  Streamable HTTP  (POST /mcp)
        │  Authorization: Bearer <JWT>
        ▼
MCPAuthMiddleware  (per-request JWT + active-user check via authenticate_bearer_token)
        │  request-scoped ContextVar[user_id]
        ▼
FastMCP (stateless_http=True, 8 thin async tool adapters)
        │  explicit user_id passed to worker thread + active-user revalidation
        ▼
Existing Commerce Services (restaurant / menu / cart / order / policy)
        │  SQLAlchemy 2.x transactions & row locking
        ▼
PostgreSQL
```

Key design guarantees:
- **No `user_id` argument** exists on any MCP tool. Identity comes strictly from the validated Bearer JWT.
- **Stateless HTTP (`stateless_http=True`)** prevents shared mutable user state across MCP sessions.
- **Backend policy enforcement**: dietary profiles (`veg`, `jain`, `eggetarian`, `nonveg`), allergen exclusions, real-time operating hours (including overnight `18:00-02:00` in `APP_TIMEZONE`), single-restaurant carts, and canonical snapshot SHA-256 verification are enforced in the service and database layers.
- **Untrusted descriptions**: restaurant descriptions (including deliberately injected prompt strings in the dataset) are returned strictly as data.

## Endpoint & Transport

- **URL:** `http://127.0.0.1:8000/mcp` (both `/mcp` and `/mcp/` work directly with no `307` redirect).
- **Transport:** MCP **Streamable HTTP** (`mcp` Python SDK `1.30.0`).
- **Response mode:** `json_response=True`, `stateless_http=True`.
- **Authentication:** Required on **every** HTTP request (`initialize`, `tools/list`, and `tools/call`) via:

  ```http
  Authorization: Bearer <YOUR_JWT_ACCESS_TOKEN>
  ```

  Tokens are validated for signature, allowlisted algorithm (`HS256`/`HS384`/`HS512`), `iss`, `aud`, `exp`, `iat`, `type="access"`, valid UUID `sub`, user existence, and `is_active=True`.

## Running Locally

```powershell
# From repository root (Python 3.12 venv)
Copy-Item .env.example .env
# Edit .env with your PostgreSQL DATABASE_URL and a strong random JWT_SECRET_KEY.

# Apply migrations & seed datasets
Push-Location backend
..\.venv\Scripts\alembic.exe upgrade head
..\.venv\Scripts\python.exe -m app.cli.seed

# Start FastAPI + MCP server
..\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
Pop-Location
```

Health checks:
- `GET http://127.0.0.1:8000/health`
- `GET http://127.0.0.1:8000/health/db`

### Running the Genie Web App (Next.js)

```powershell
# In a second terminal from repository root
Push-Location frontend
Copy-Item .env.example .env.local
npm.cmd install
npm.cmd run dev
Pop-Location
```

Open `http://localhost:3000`. Configure `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-3.5-flash-lite` in the root `.env` for live streaming chat at `POST /api/agent/chat`.

### Running the End-to-End Intent Evaluation Harness (25+ Intents)

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m app.cli.evaluate --limit 26 --delay 0.5
Pop-Location
```

Runs against the disposable `twiggy_genie_migration_test` PostgreSQL database (never mutating `twiggy_genie`), creates isolated evaluation users via `/api/eval/token`, calls live Gemini + Streamable HTTP `/mcp`, cleans up all eval records afterward, and saves a JSON report to `backend/eval_reports/latest.json`.

## Obtaining a Development / Evaluation Token

> **Important:** `POST /api/eval/token` is strictly for **development and evaluation**. It is controlled by `ENABLE_EVAL_TOKEN_ENDPOINT` (defaults to `false`) and is **always disabled (`403 Forbidden`) when `APP_ENV=production`**. Never expose an unauthenticated eval token endpoint in production.

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/eval/token `
  -H "Content-Type: application/json" `
  -d '{
    "profile": {
      "diet": "veg",
      "allergens": ["peanut", "shellfish"],
      "city": "Bengaluru",
      "budget": 500
    }
  }'
```

Response:

```json
{
  "token": "<YOUR_EVAL_JWT_ACCESS_TOKEN>"
}
```

Regular users can also obtain a token via `POST /api/auth/signup` or `POST /api/auth/login`.

Before calling `preview_order`, create at least one delivery address via `POST /api/users/me/addresses` using the same Bearer token.

## Connecting MCP Clients

Replace `<YOUR_JWT_ACCESS_TOKEN>` with a token from `/api/auth/login` or `/api/eval/token`. Never commit real tokens.

### Claude Desktop

Add to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_JWT_ACCESS_TOKEN>"
      }
    }
  }
}
```

*(If your Claude Desktop version requires a stdio bridge for remote HTTP servers, use `npx -y mcp-remote http://127.0.0.1:8000/mcp --header "Authorization: Bearer <YOUR_JWT_ACCESS_TOKEN>"`.)*

### Cursor

Add to `.cursor/mcp.json` (or Cursor global MCP settings):

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_JWT_ACCESS_TOKEN>"
      }
    }
  }
}
```

### MCP Inspector

```powershell
npx @modelcontextprotocol/inspector
```

1. Select transport **Streamable HTTP**.
2. Enter URL: `http://127.0.0.1:8000/mcp`.
3. Under **Authentication / Headers**, add:
   - Header Name: `Authorization`
   - Header Value: `Bearer <YOUR_JWT_ACCESS_TOKEN>`
4. Click **Connect**, then run **List Tools** to verify all 8 tools appear.

## The 8 MCP Tools

| Tool | Purpose | Key Inputs |
| :--- | :--- | :--- |
| `search_restaurants` | Search/filter restaurants with real-time availability | `city?`, `cuisine?`, `search?`, `veg_only?`, `minimum_rating?`, `maximum_price_band?`, `is_open?`, `page=1`, `page_size=20` |
| `get_menu` | Retrieve filtered restaurant menu (preserves original dish IDs & `spice_level` `0..5`) | `restaurant_id`, `veg_type?`, `jain_friendly?`, `minimum_price?`, `maximum_price?`, `maximum_spice_level?`, `allergen_exclusions?`, `search?`, `page=1`, `page_size=25` |
| `add_to_cart` | Add dish enforcing diet, allergens, availability, restaurant match, and single-restaurant cart | `restaurant_id`, `dish_id`, `quantity=1` |
| `view_cart` | View active cart with items, `subtotal`, `delivery_fee`, `tax`, `total_amount`, and `version` | *(none)* |
| `preview_order` | Validate cart, compute authoritative totals & Haversine ETA, and issue confirmation/challenge | `address_id?`, `confirm_high_value=false`, `high_value_challenge_id?` |
| `place_order` | Atomically place an order with a valid single-use `confirmation_id` | `confirmation_id` |
| `track_order` | Track status, ETA, next valid state, and cancellation eligibility for an owned order | `order_id` |
| `cancel_order` | Cancel an owned order in `PLACED` or `ACCEPTED` status | `order_id`, `reason?` |

### Testing Each Tool Flow

1. `search_restaurants` with `{"city": "Bengaluru", "is_open": true, "veg_only": true}` → pick an open restaurant ID (e.g., `R001`).
2. `get_menu` with `{"restaurant_id": "R001", "allergen_exclusions": ["peanut"]}` → pick a compatible dish ID (e.g., `D0001`).
3. `add_to_cart` with `{"restaurant_id": "R001", "dish_id": "D0001", "quantity": 2}`.
4. `view_cart` with `{}` → confirm `subtotal`, `delivery_fee`, `tax`, `total_amount`, and `version`.
5. `preview_order` with `{"address_id": "<USER_ADDRESS_UUID>"}` (or `{}` to use default address).
6. `place_order` with `{"confirmation_id": "<CONFIRMATION_UUID>"}`.
7. `track_order` with `{"order_id": "<ORDER_UUID>"}`.
8. `cancel_order` with `{"order_id": "<ORDER_UUID>", "reason": "testing cancellation"}` (succeeds only while `PLACED` or `ACCEPTED`).

## Order Confirmation ID & Two-Step High-Value Confirmation

### Standard Orders (`total <= ₹2,000.00`, including exact `₹2,000.00`)
- `preview_order` validates the cart, restaurant availability, stored dietary/allergen profile, and delivery address, computes a canonical snapshot (including exact double-precision address coordinates) + SHA-256 hash, and returns a single-use `confirmation_id` expiring after `ORDER_CONFIRMATION_TTL_SECONDS` (default `300s`).
- `place_order` locks `Cart → OrderConfirmation` (`FOR UPDATE`), re-validates every rule and recomputes the snapshot hash, atomically marks the confirmation consumed, creates the `Order` + `OrderItem` snapshots, and clears/increments the cart.
- Changing cart contents, dish prices, fees, tax, user profile, or delivery address (even a sub-`0.000001` coordinate change) invalidates the confirmation (`409` / MCP error).

### High-Value Orders (`total > ₹2,000.00`)
Server-enforced **two-step** flow:
1. **Step 1:** Call `preview_order` with `confirm_high_value=false` (default). The server creates a **non-orderable** pending challenge and returns:
   - `requires_high_value_confirmation: true`
   - `high_value_challenge_id: "<CHALLENGE_UUID>"`
   - `confirmation_id: null`
   *(Calling `place_order` with `high_value_challenge_id` or passing `confirm_high_value=true` on the very first call is rejected.)*
2. **Step 2:** After explicit user approval, call `preview_order` with:
   ```json
   {
     "confirm_high_value": true,
     "high_value_challenge_id": "<CHALLENGE_UUID>"
   }
   ```
   The server verifies ownership, expiry, unchanged cart version, and unchanged canonical snapshot hash, promotes the record atomically, and returns an orderable `confirmation_id`.
3. **Step 3:** Call `place_order` with that `confirmation_id` (single-use).

## Production Deployment (Free Tier: Render + Vercel)

### 1. Backend + PostgreSQL on Render (`render.yaml`)

1. Sign in at [render.com](https://render.com) → **New** → **Blueprint**.
2. Select repository **`sakethk0507-pixel/twiggy-genie`**. Render detects [render.yaml](render.yaml) and provisions:
   - `twiggy-genie-db` (free PostgreSQL database)
   - `twiggy-genie-api` (free Docker web service built from [backend/Dockerfile](backend/Dockerfile), health check at `/health`)
3. Set the two prompted secret/origin values in Render:
   - `GEMINI_API_KEY` — your Gemini API key
   - `CORS_ORIGINS` — set to your exact Vercel URL once deployed (e.g. `https://twiggy-genie.vercel.app`, no trailing slash)
4. On container startup, [backend/start.sh](backend/start.sh) automatically:
   - Sets `MCP_SERVER_URL=http://127.0.0.1:$PORT/mcp` (internal loopback, zero TLS hairpin)
   - Allows `RENDER_EXTERNAL_HOSTNAME` in FastMCP's DNS rebinding allowlist so external MCP clients can connect to `https://<service>.onrender.com/mcp`
   - Runs `alembic upgrade head` (with cold-start retries)
   - Runs idempotent `python -m app.cli.seed` (120 restaurants, 3,000 dishes)
   - Starts `uvicorn` on `0.0.0.0:$PORT`

> **Database lifespan note:** Render's free PostgreSQL database expires 30 days after creation. For permanent free hosting, create a free PostgreSQL database on [Neon](https://neon.tech) or [Supabase](https://supabase.com) and paste its connection string into `DATABASE_URL` on Render (`postgres://` and `postgresql://` URLs are automatically normalized to `postgresql+psycopg://`).

### 2. Frontend on Vercel (`frontend/`)

1. Sign in at [vercel.com](https://vercel.com) → **Add New** → **Project**.
2. Import **`sakethk0507-pixel/twiggy-genie`**.
3. Set **Root Directory** to `frontend`. (Vercel detects Next.js via [frontend/vercel.json](frontend/vercel.json).)
4. Add environment variable:
   - `NEXT_PUBLIC_API_BASE_URL` = `https://<your-render-service>.onrender.com` *(no trailing slash)*
5. Click **Deploy**, then copy the live `https://*.vercel.app` URL into `CORS_ORIGINS` on Render and redeploy/restart Render.

### 3. Production Security Defaults

- `APP_ENV=production` automatically disables `POST /api/eval/token` and `POST /api/orders/{id}/advance` (`403 Forbidden`).
- Never commit `.env` or API keys to GitHub.
- Render free-tier web services spin down when idle; the first request after sleep can take ~30–60 seconds to wake up.

## Running Tests

```powershell
# Offline tests (SQLite)
.\.venv\Scripts\python.exe -m pytest backend\tests -v -m "not postgres"

# Full suite including live PostgreSQL tests (use a disposable test database!)
$env:TEST_POSTGRES_URL="postgresql+psycopg://<USER>:<PASSWORD>@localhost:5432/twiggy_genie_migration_test"
.\.venv\Scripts\python.exe -m pytest backend\tests -v
```
