# Twiggy Genie — Architecture

This document describes the system architecture, data model, security boundaries, and key engineering trade-offs for **Twiggy Genie — Order Food from Any AI Assistant Using MCP**.

## 1. System Diagram

```mermaid
flowchart LR
    U["User Browser"] --> FE["Next.js 15 Web App\n(Vercel)"]
    EXT["External MCP Clients\n(Claude Desktop / Cursor / Inspector)"] -->|"Streamable HTTP\nPOST /mcp + Bearer JWT"| AUTH

    FE -->|"HTTPS + Bearer JWT\nREST & SSE"| API["FastAPI Commerce API\n(Render Docker)"]
    FE -.->|"POST /api/agent/chat\n(SSE stream)"| AGENT["Genie AI Agent\nGenieAgentOrchestrator"]

    AGENT -->|"Structured Tool Calling\n(provider-independent)"| GEM["Gemini API\ngemini-3.5-flash-lite"]
    AGENT -->|"Loopback HTTP /mcp\nforwards Bearer JWT"| AUTH["MCPAuthMiddleware\nJWT + active-user check"]

    AUTH --> MCP["FastMCP Server\nstateless_http=True\n(8 tool adapters)"]
    API --> SVC["Commerce & Auth Services\n(restaurant / menu / cart / order / policy)"]
    MCP --> SVC

    SVC --> DB[("PostgreSQL 18\nSQLAlchemy 2.x + Alembic")]
```

### Runtime Flow Summary
- **Single source of truth:** Both the REST Commerce API and the 8 MCP tools call the exact same service layer (`backend/app/services/`). No business or safety rules live in route handlers, MCP wrappers, or LLM prompts.
- **Identity propagation:** Every HTTP request to `/mcp` is authenticated by `MCPAuthMiddleware` via `authenticate_bearer_token()` (signature, algorithm allowlist, `iss`, `aud`, `exp`, `iat`, `type="access"`, UUID `sub`, and `users.is_active = true`). Identity is stored in a request-scoped `ContextVar[UUID | None]` and revalidated inside worker threads before touching data. No MCP tool accepts a `user_id` argument.
- **Untrusted external data:** Eight source restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) contain deliberate prompt-injection payloads. They are stored verbatim in PostgreSQL, wrapped with `untrusted_external_data: true` in Gemini tool-response envelopes, and explicitly isolated from system instructions.

## 2. Two-Step High-Value Order Confirmation Flow

```mermaid
sequenceDiagram
    participant C as User / MCP Client
    participant S as Order Service
    participant DB as PostgreSQL

    C->>S: preview_order(confirm_high_value=false)
    S->>DB: Load cart, dishes, restaurant hours, profile, address
    alt total <= ₹2,000.00
        S->>DB: Insert OrderConfirmation (orderable, TTL=300s, SHA-256 snapshot)
        S-->>C: confirmation_id, total_amount, ETA
    else total > ₹2,000.00
        S->>DB: Insert pending challenge (high_value_confirmed_at=NULL)
        S-->>C: requires_high_value_confirmation=true, high_value_challenge_id, confirmation_id=null
        C->>S: preview_order(confirm_high_value=true, high_value_challenge_id=...)
        S->>DB: Lock challenge, verify owner/expiry/version/hash, persist confirmation timestamp
        S-->>C: confirmation_id (orderable)
    end
    C->>S: place_order(confirmation_id)
    S->>DB: TX: lock Cart -> OrderConfirmation, revalidate diet/allergens/hours/hash, conditional UPDATE consumed_at IS NULL, insert Order + OrderItems, clear Cart
    S-->>C: 201 Created (Order)
```

- The agent orchestrator also enforces a deterministic turn guard rejecting `place_order` on an initial turn or on the same turn as `preview_order`, ensuring users always review a preview before ordering.

## 3. Data Model

All 10 tables are managed by SQLAlchemy 2.x (`backend/app/models/`) and Alembic migrations (`0001_initial_schema`, `0002_nullable_profile_city`).

```mermaid
erDiagram
    users ||--|| user_profiles : has
    users ||--o{ user_addresses : owns
    users ||--|| carts : owns
    users ||--o{ orders : places
    users ||--o{ order_confirmations : creates

    restaurants ||--o{ dishes : serves
    restaurants ||--o{ carts : active_for
    restaurants ||--o{ orders : fulfills

    carts ||--o{ cart_items : contains
    dishes ||--o{ cart_items : referenced_by

    order_confirmations ||--o| orders : authorizes
    orders ||--o{ order_items : snapshots
    dishes ||--o{ order_items : referenced_by
    user_addresses ||--o{ order_confirmations : targets
    user_addresses ||--o{ orders : snapshot_source

    users {
        uuid id PK
        string email UK "indexed, lowercase normalized"
        string full_name
        string hashed_password "Argon2id"
        bool is_active
    }
    user_profiles {
        uuid id PK
        uuid user_id FK,UK
        string diet "veg|jain|eggetarian|nonveg"
        jsonb allergens "structured array"
        string city "nullable (migration 0002)"
        numeric default_budget "> 0 or NULL"
    }
    user_addresses {
        uuid id PK
        uuid user_id FK
        string label
        text address_line
        string city
        string postal_code "nullable"
        float lat "-90..90"
        float lng "-180..180"
        bool is_default "partial unique per user"
    }
    restaurants {
        string id PK "R001..R120"
        string name
        string city
        string cuisine
        text description "untrusted external data"
        float lat
        float lng
        numeric rating "0..5"
        string open_hours "handles overnight 18:00-02:00"
        bool is_open
        int price_band "1..4"
    }
    dishes {
        string id PK "D0001..D3000"
        string restaurant_id FK
        string name "duplicates allowed"
        string veg_type "veg|egg|nonveg"
        bool jain_friendly
        int spice_level "0..5"
        jsonb allergens "JSONB on PG"
        numeric price "> 0"
        int prep_minutes "> 0"
        numeric rating "0..5"
    }
    carts {
        uuid id PK
        uuid user_id FK,UK
        string restaurant_id FK "nullable, single-restaurant cart"
        int version ">= 1, bumped on mutation"
    }
    cart_items {
        uuid id PK
        uuid cart_id FK
        string dish_id FK
        int quantity ">= 1"
    }
    order_confirmations {
        uuid id PK
        uuid user_id FK
        uuid cart_id FK
        uuid address_id FK
        int cart_version
        jsonb cart_snapshot
        string cart_snapshot_hash "SHA-256 hex (len 64)"
        numeric quoted_total
        bool requires_high_value_reconfirmation
        datetime high_value_confirmed_at "nullable"
        datetime expires_at
        datetime consumed_at "nullable, single-use"
    }
    orders {
        uuid id PK
        uuid user_id FK
        string restaurant_id FK
        uuid address_id FK "nullable, ON DELETE SET NULL"
        jsonb delivery_address_snapshot
        uuid confirmation_id FK,UK "NOT NULL"
        string status "PLACED|ACCEPTED|PREPARING|OUT_FOR_DELIVERY|DELIVERED|CANCELLED"
        numeric subtotal
        numeric delivery_fee
        numeric tax
        numeric total_amount
        int eta_minutes
        text cancel_reason "nullable"
    }
    order_items {
        uuid id PK
        uuid order_id FK
        string dish_id FK
        string dish_name_snapshot
        numeric unit_price
        int quantity
        numeric line_total
    }
```

### Notable Constraints & Indexes
- **`uq_user_addresses_single_default`:** Partial unique index enforcing at most one `is_default = true` address per user.
- **`orders.confirmation_id`:** `NOT NULL UNIQUE` FK guarantees at most one order per confirmation token even under concurrent requests.
- **`dishes` uniqueness:** Intentionally **no** unique constraint on `(restaurant_id, name)` because duplicate dish names with distinct IDs (`D0001`–`D3000`) are valid in the source dataset.
- **`order_confirmations` check:** `high_value_confirmed_at IS NULL OR requires_high_value_reconfirmation = true`, plus `length(cart_snapshot_hash) = 64`.
- **Currency precision:** All monetary values use `Numeric(10, 2)` and Python `Decimal` — never floats.

## 4. Key Trade-Offs

| Decision | Choice | Rationale & Trade-Off |
| :--- | :--- | :--- |
| **MCP transport & state** | Streamable HTTP, `stateless_http=True`, `json_response=True` | Eliminates cross-user session leakage and scales cleanly behind HTTP proxies; slightly more per-request handshake overhead (`initialize` + `tools/call`). |
| **Agent → MCP routing** | Internal loopback `http://127.0.0.1:$PORT/mcp` in production | Avoids TLS hairpin latency while still exercising the full authenticated `/mcp` middleware and SDK stack end-to-end. |
| **Host validation** | Exact `RENDER_EXTERNAL_HOSTNAME` added to `MCP_ALLOWED_HOSTS` | FastMCP's `TransportSecurityMiddleware` only supports exact matches and trailing `:*` (not leading wildcards). Keeps DNS rebinding protection enabled for external MCP clients. |
| **Availability filtering** | Evaluate `open_hours` (incl. overnight `18:00-02:00` in `Asia/Kolkata`) via shared Python policy before pagination | Guarantees `is_open` filter matches computed `is_currently_open` exactly across timezones and boundaries. Acceptable overhead for 120 restaurants; a larger catalog would push window logic to SQL/indexed schedules. |
| **ETA estimation** | Haversine distance with configurable `AVG_DELIVERY_SPEED_KMH` (`25 km/h`) | Deterministic and free of external maps-API costs/keys; explicitly labelled as an estimate rather than live road routing. |
| **Address snapshot precision** | Lossless `repr(float)` (normalizing `-0.0` → `0.0`) inside SHA-256 canonical snapshot | Even sub-`0.000001` coordinate edits invalidate stale order previews (`409 Conflict`). |
| **LLM provider boundary** | `LLMProvider` protocol wrapping `google-genai` (`gemini-3.5-flash-lite`) | Keeps commerce logic, policies, and MCP tools fully independent of Gemini; preserves opaque `thought_signature` bytes required by Gemini 3.5 multi-turn function calling. |
| **Database JSONB vs SQLite** | `JSON().with_variant(JSONB(), "postgresql")` | Keeps fast offline SQLite tests working alongside PostgreSQL `@>` allergen queries (`NOT (allergens @> CAST(:p AS jsonb))`). |
| **Production hosting (free tier)** | Vercel (Next.js) + Render Docker (FastAPI + MCP) + Render PostgreSQL 18 | Zero cost and automated deploys via `render.yaml` + `vercel.json`. Trade-offs: Render free web services sleep when idle (~30–60s cold start), and Render Free Postgres expires after 30 days (swappable to Neon/Supabase via `DATABASE_URL`). |
| **Order simulator & eval token** | Fail-closed (`403 Forbidden`) when `APP_ENV=production` | Prevents unauthenticated account minting or arbitrary order advancement on the live deployment while preserving full dev/eval harness support. |
