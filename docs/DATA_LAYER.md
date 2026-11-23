# Data layer

Three stores, as in G§3.1 / G§4. The tools never touch them directly: each tool calls one domain service, and every service reads through the `Repository` protocol (`storage/db.py`), the `RedisStore` (`storage/redis_store.py`) or the `PolicyVectorStore` (`storage/vector_store.py`). `runtime.py` builds the three from `.env` and `/healthz` checks each.

## PostgreSQL — system of record

- **Schema:** `storage/schema.sql` (DDL G§4.1): `customer`, `product`, `product_variant`, `orders`, `order_item`, `shipment`, `shipment_event`, `installation`, `warranty_rma`, `promotion`, `agent_activity`, `audit_log`. All tables live in a dedicated schema (`VOXCARE_DB_SCHEMA`, default `voxcare`), so the database can be shared.
- **Fixtures:** `storage/seed.py` inserts the G§17 rows: CUST-001 / CUST-002, ORD-1001 (no shipment yet), ORD-1002 (in transit, ETA 2026-10-15), ORD-1003 (delivered 2026-10-02), ORD-2002 (another customer), the Samsung / LG 55-inch TVs, VOXCOM_500K and the retired VOXCOM_TET_500K, and the fixture sessions. Order ids are 32-character hex (`order_id_for`), order codes are `ORD-####`.
- **Audit log** is append-only: the `voxcare_app` role has `UPDATE`, `DELETE` and `TRUNCATE` revoked (when the connecting user may manage roles), and two rules turn any `UPDATE` / `DELETE` into a no-op for every user. `order_id` is the hex FK; `order_code` and `tool_name` are inside `request_payload_json` (G-4). Rows are masked for PII before they are written.
- **Concurrency:** writes use optimistic concurrency (`UPDATE orders SET …, version = version + 1 WHERE order_code = %s AND version = %s`, G§11.4); a lost race is a `VERSION_CONFLICT`.
- **Driver:** psycopg 3 with a synchronous connection pool, called through `asyncio.to_thread`, so it runs on Windows' default event loop. Each connection sets `search_path`, `statement_timeout=1500` and `timezone=GMT` (offset 0 like UTC, but built into PostgreSQL, so it also works with the embedded server on Windows, which ships no time-zone files).

`scripts/init_db.py` creates the schema when missing and seeds it; `--reset` drops and reseeds (fresh demo fixtures). The app does the same on start (`VOXCARE_DB_RESET_ON_START=on` to always reseed).

**Where PostgreSQL comes from:**

1. `DATABASE_URL` set → that server (Docker: `docker compose up -d`; the bundled compose file exposes `postgresql://voxcare:voxcare@127.0.0.1:5432/voxcare`).
2. `DATABASE_URL` empty and the `localdb` group installed (`uv sync --group localdb`, Python 3.12 or older) → an embedded PostgreSQL in `data/pg`, run by `storage/embedded_pg.py` with the binaries from the `pgserver` wheel. The server runs in its own hidden console and process group, so Ctrl+C in the terminal stops the app, and the app then stops PostgreSQL cleanly (`pg_ctl stop -m fast`). Its log is `data/pg.log`, outside the data directory: on Windows a log inside it collides with the fsync PostgreSQL runs during crash recovery (sharing violation). Start-up waits up to 120 s, enough for a crash recovery. A server left running by an earlier run is stopped and restarted cleanly; one started by another live process (`init_db.py` next to the app) is shared. Data persists between runs; stop the app and delete `data/pg` to start over.
3. `VOXCARE_DATA_BACKEND=memory` → `MemoryRepository`, the same rows and the same queries in process memory. Nothing persists. It is what the unit tests use.

## VoxCare ↔ VoxCom data link

The storefront (`/api/shop`), the back office (`/api/backoffice`) and the assistant's tools are built by `runtime.assemble()` on **one** repository. There is no copy and no sync job: an order placed in the shop, a stock adjustment in the warehouse or a listing hidden by an admin is what the assistant reads on its next turn, on both the memory and the PostgreSQL backend.

| The customer asks | The assistant reads | Same row the shop shows |
| --- | --- | --- |
| "What's the status of ORD-…?", "Đơn … thế nào rồi?" | `orders`, `order_item`, `shipment` for the verified caller only | order page in "Đơn hàng của tôi" |
| "Show my recent orders" | order history of the bound `customer_id` | order list |
| "Is AC-SAM-10 in stock?", "Do you have air fryers?" | `product_variant.stock_quantity` through `search_catalog` | the stock label on the product card |
| "Tell me more about RC-TOS-18" | `product`, `product_variant` specs and price | product page |

- **Stock label.** `rules.LOW_STOCK = 3`: 0 is out of stock, 1 to 3 is "only a few left" / "chỉ còn ít hàng", more is in stock. `ops.shop.availability` and `CatalogService.availability` use the same constant, so the shop and the assistant never disagree. The count itself is never said aloud (policy 5.2).
- **Hidden listings.** Product queries join `product_content` (`LEFT JOIN … WHERE COALESCE(c.listing_status, 'active') = 'active'`; the memory backend skips the same products), so a model taken off the storefront is not offered by the assistant either. A product without a content row counts as active.
- **Ownership.** A shop session opens the assistant with the signed-in customer already bound and verified; another customer's order code reads as not found.
- **Shop sign-in.** `customer_credential` (`storage/schema_ops.sql`) holds one login per customer: a unique username and a PBKDF2 password hash. Registration and password reset confirm the phone number with a one-time code, so a number that already has phone or assistant orders keeps them.
- **Anti-scraping still applies.** The FR-SEC-01 throttle limits distinct SKUs per session, also for a signed-in shopper.

Tests: `tests/test_data_link.py` (both backends; PostgreSQL when `VOXCARE_TEST_DATABASE_URL` is set).

## Redis — volatile session state

| Key | Content | TTL |
| --- | --- | --- |
| `session:{session_id}` | bound `customer_id`, verification state, active order, slot state, turn epoch, paused topic, LLM failover state, masked history | 1800 s (`VOXCARE_SESSION_TTL_S`), refreshed on every turn |
| `pending_action:{action_id}` | guarded-write `PendingAction` (preview hash, status, confirmations) | 300 s (`VOXCARE_PENDING_ACTION_TTL_S`) |
| `idem:{idempotency_key}` | `action_id`; created with `NX`, so a key is never reused for a second action | 300 s |
| `handoff:{handoff_id}`, `session_handoffs:{session_id}` | `HandoffContextPacket` (trigger reason, priority, order, ticket, masked summary, transcript and symptom history) | expires with the session |
| `throttle:{session_id}` | sorted set of distinct catalog SKUs, scored by time (FR-SEC-01: 4 SKUs per 120 s) | 120 s window |

`REDIS_URL` empty → an in-process fakeredis server with the same commands. It is not shared between processes, which is fine for one uvicorn worker.

## Chroma — policy corpus

Collection `voxcom_policy_v1`, the 29 clauses of `domain/data/policies.json` (built from `docs/policy/VOXCOM_CUSTOMER_POLICY.md` by `scripts/sync_policy_corpus.py --write`), cosine space, embeddings computed by `storage/embeddings.py`. Persisted in `CHROMA_PATH` (default `data/chroma`); an empty `CHROMA_PATH` uses a temporary directory per process. The collection carries a fingerprint of the corpus, the embedding model and the embedded-text recipe and is rebuilt when any of them changes. Retrieval and the threshold: [POLICY_RETRIEVAL.md](POLICY_RETRIEVAL.md).

## Fake VoxCom OMS

`storage/fake_oms.py` stands in for the fulfilment system the guarded writes would call. It applies cancellations, reschedules, address changes and reversals to the repository under OCC, keeps an idempotency ledger keyed by `mutation_idempotency_key`, and has test knobs to hold a commit, lose a response, refuse an abort, or mark a refund as dispatched. It is used only when `VOXCARE_WRITE_MODE=fake_oms`; the default `record_only` never mutates an order.
