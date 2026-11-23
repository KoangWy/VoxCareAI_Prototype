-- VoxCom / VoxCare operations schema (storefront, back-office OMS, call-center console).
-- Idempotent: applied on every start after schema.sql, inside the same PostgreSQL schema.
-- Core tables of the report's ERD (schema.sql) keep their shape; operations data lives in side tables.

-- Carriers named in policy clause 1.3 (GHN, GHTK, J&T Express, SPX Express, Viettel Post).
ALTER TABLE shipment DROP CONSTRAINT IF EXISTS shipment_carrier_name_check;
ALTER TABLE shipment ADD CONSTRAINT shipment_carrier_name_check
  CHECK (carrier_name IN ('GHN','GHTK','ViettelPost','J&T','SPX'));

CREATE TABLE IF NOT EXISTS ops_meta (
  meta_key    VARCHAR(64) PRIMARY KEY,
  meta_value  TEXT        NOT NULL
);

-- Storefront content of a product (the ERD's product row stays as designed).
CREATE TABLE IF NOT EXISTS product_content (
  product_id         VARCHAR(32)   PRIMARY KEY REFERENCES product,
  display_name       VARCHAR(160),                  -- Vietnamese storefront name; product_name stays the model line
  short_description  TEXT          NOT NULL,
  description        TEXT          NOT NULL,
  highlights_json    JSONB,
  origin_country     VARCHAR(64),
  list_price         DECIMAL(14,2),                 -- struck-through reference price, nullable
  listing_status     VARCHAR(16)   NOT NULL DEFAULT 'active' CHECK (listing_status IN ('active','hidden')),
  featured           BOOLEAN       NOT NULL DEFAULT FALSE,
  updated_at         TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

-- Checkout facts the ERD's orders row does not carry.
CREATE TABLE IF NOT EXISTS order_extra (
  order_id           VARCHAR(32)   PRIMARY KEY REFERENCES orders,
  channel            VARCHAR(16)   NOT NULL DEFAULT 'web',      -- web | staff
  recipient_name     VARCHAR(100)  NOT NULL,
  recipient_phone    VARCHAR(20)   NOT NULL,
  subtotal           DECIMAL(14,2) NOT NULL,
  shipping_fee       DECIMAL(14,2) NOT NULL DEFAULT 0,
  discount_amount    DECIMAL(14,2) NOT NULL DEFAULT 0,
  voucher_code       VARCHAR(32),
  need_installation  BOOLEAN       NOT NULL DEFAULT FALSE,
  customer_note      TEXT,
  cancel_reason      VARCHAR(64),
  cancel_note        TEXT,
  cancelled_by       VARCHAR(64),
  cancelled_at       TIMESTAMPTZ,
  delivery_attempts  INT           NOT NULL DEFAULT 0,
  delivery_zone      VARCHAR(16),                   -- inner (<=10 km) | outer (10-30 km) | remote (>30 km)
  fee_breakdown_json JSONB
);
ALTER TABLE order_extra ADD COLUMN IF NOT EXISTS delivery_zone VARCHAR(16);
ALTER TABLE order_extra ADD COLUMN IF NOT EXISTS fee_breakdown_json JSONB;
ALTER TABLE order_extra ADD COLUMN IF NOT EXISTS invoice_json JSONB;      -- company VAT invoice details
ALTER TABLE product_content ADD COLUMN IF NOT EXISTS display_name VARCHAR(160);

CREATE TABLE IF NOT EXISTS payment_txn (
  txn_id        VARCHAR(40)   PRIMARY KEY,
  order_id      VARCHAR(32)   NOT NULL REFERENCES orders,
  method        VARCHAR(16)   NOT NULL,
  kind          VARCHAR(16)   NOT NULL CHECK (kind IN ('charge','refund')),
  amount        DECIMAL(14,2) NOT NULL,
  status        VARCHAR(16)   NOT NULL CHECK (status IN ('pending','succeeded','failed')),
  provider_ref  VARCHAR(64),
  created_at    TIMESTAMPTZ   NOT NULL,
  updated_at    TIMESTAMPTZ   NOT NULL
);
CREATE INDEX IF NOT EXISTS payment_txn_order_idx ON payment_txn (order_id);

CREATE TABLE IF NOT EXISTS inventory_movement (
  movement_id  VARCHAR(40)  PRIMARY KEY,
  sku          VARCHAR(64)  NOT NULL,
  delta        INT          NOT NULL,
  balance      INT          NOT NULL,
  reason       VARCHAR(32)  NOT NULL,    -- order_reserved | order_released | return_restock | adjustment | receipt
  reference    VARCHAR(64),
  staff_id     VARCHAR(32),
  created_at   TIMESTAMPTZ  NOT NULL
);
CREATE INDEX IF NOT EXISTS inventory_movement_sku_idx ON inventory_movement (sku, created_at);

CREATE TABLE IF NOT EXISTS return_request (
  return_id      VARCHAR(32)  PRIMARY KEY,
  order_id       VARCHAR(32)  NOT NULL REFERENCES orders,
  customer_id    VARCHAR(32)  NOT NULL REFERENCES customer,
  order_item_id  VARCHAR(32)  NOT NULL REFERENCES order_item,
  reason_code    VARCHAR(32)  NOT NULL,   -- defect | wrong_item | damaged_in_transit | change_of_mind
  detail         TEXT,
  status         VARCHAR(16)  NOT NULL CHECK (status IN ('requested','approved','rejected','received','refunded')),
  decided_by     VARCHAR(32),
  decision_note  TEXT,
  created_at     TIMESTAMPTZ  NOT NULL,
  updated_at     TIMESTAMPTZ  NOT NULL
);

CREATE TABLE IF NOT EXISTS product_review (
  review_id    VARCHAR(40)  PRIMARY KEY,
  product_id   VARCHAR(32)  NOT NULL REFERENCES product,
  customer_id  VARCHAR(32)  NOT NULL REFERENCES customer,
  order_id     VARCHAR(32)  REFERENCES orders,
  rating       INT          NOT NULL CHECK (rating BETWEEN 1 AND 5),
  comment      TEXT,
  created_at   TIMESTAMPTZ  NOT NULL
);

-- Internal accounts (FR-12) and the editable role → permission matrix (US-C02).
CREATE TABLE IF NOT EXISTS staff_user (
  staff_id       VARCHAR(32)   PRIMARY KEY,
  username       VARCHAR(64)   NOT NULL UNIQUE,
  full_name      VARCHAR(100)  NOT NULL,
  role           VARCHAR(16)   NOT NULL CHECK (role IN ('agent','supervisor','ops','admin')),
  password_hash  VARCHAR(255)  NOT NULL,
  status         VARCHAR(16)   NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
  presence       VARCHAR(16)   NOT NULL DEFAULT 'offline' CHECK (presence IN ('offline','available','busy','break')),
  must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
  created_at     TIMESTAMPTZ   NOT NULL,
  last_login_at  TIMESTAMPTZ
);

-- Shop sign-in (storefront): one login per customer. The phone number is confirmed with a one-time code when the
-- login is created, so a number that already has orders (phone, assistant) keeps them.
CREATE TABLE IF NOT EXISTS customer_credential (
  customer_id          VARCHAR(32)   PRIMARY KEY REFERENCES customer,
  username             VARCHAR(32)   NOT NULL UNIQUE,
  password_hash        VARCHAR(255)  NOT NULL,
  created_at           TIMESTAMPTZ   NOT NULL,
  password_changed_at  TIMESTAMPTZ   NOT NULL,
  last_login_at        TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS role_permission (
  role        VARCHAR(16)  NOT NULL,
  permission  VARCHAR(48)  NOT NULL,
  PRIMARY KEY (role, permission)
);

-- The call-center queue: one row per handoff request (voice) or web support request.
CREATE TABLE IF NOT EXISTS support_ticket (
  ticket_id          VARCHAR(32)  PRIMARY KEY,           -- TICK-CS-####
  handoff_id         VARCHAR(40),
  session_id         VARCHAR(64),
  customer_id        VARCHAR(32)  REFERENCES customer,
  order_code         VARCHAR(32),
  channel            VARCHAR(16)  NOT NULL CHECK (channel IN ('voice','web','staff')),
  trigger_reason     VARCHAR(64)  NOT NULL,
  priority           VARCHAR(16)  NOT NULL CHECK (priority IN ('NORMAL','HIGH','URGENT')),
  status             VARCHAR(20)  NOT NULL CHECK (status IN ('queued','assigned','pending_customer','resolved')),
  subject            VARCHAR(200),
  assigned_to        VARCHAR(32)  REFERENCES staff_user,
  context_json       JSONB,
  created_at         TIMESTAMPTZ  NOT NULL,
  sla_due_at         TIMESTAMPTZ  NOT NULL,
  first_response_at  TIMESTAMPTZ,
  resolved_at        TIMESTAMPTZ,
  disposition        VARCHAR(32),
  resolution_note    TEXT,
  callback_at        TIMESTAMPTZ,
  csat               INT          CHECK (csat BETWEEN 1 AND 5)
);
CREATE INDEX IF NOT EXISTS support_ticket_status_idx ON support_ticket (status, priority, created_at);
CREATE INDEX IF NOT EXISTS support_ticket_customer_idx ON support_ticket (customer_id);

CREATE TABLE IF NOT EXISTS ticket_message (
  message_id   VARCHAR(40)  PRIMARY KEY,
  ticket_id    VARCHAR(32)  NOT NULL REFERENCES support_ticket,
  sender_kind  VARCHAR(16)  NOT NULL CHECK (sender_kind IN ('customer','agent','note','system')),
  sender_id    VARCHAR(32),
  body         TEXT         NOT NULL,
  created_at   TIMESTAMPTZ  NOT NULL
);
CREATE INDEX IF NOT EXISTS ticket_message_ticket_idx ON ticket_message (ticket_id, created_at);

CREATE TABLE IF NOT EXISTS qa_review (
  review_id    VARCHAR(40)  PRIMARY KEY,
  ticket_id    VARCHAR(32)  NOT NULL REFERENCES support_ticket,
  agent_id     VARCHAR(32)  NOT NULL REFERENCES staff_user,
  reviewer_id  VARCHAR(32)  NOT NULL REFERENCES staff_user,
  scores_json  JSONB        NOT NULL,
  total_score  INT          NOT NULL,
  comment      TEXT,
  created_at   TIMESTAMPTZ  NOT NULL
);

-- Work history of every internal account (FR-13 extends AgentActivity with the acting staff member).
-- APPEND-ONLY, like audit_log.
CREATE TABLE IF NOT EXISTS staff_activity (
  activity_id   VARCHAR(40)  PRIMARY KEY,
  staff_id      VARCHAR(32)  NOT NULL,
  role          VARCHAR(16)  NOT NULL,
  action        VARCHAR(64)  NOT NULL,
  entity_type   VARCHAR(32)  NOT NULL,
  entity_id     VARCHAR(64),
  ticket_id     VARCHAR(32),
  order_code    VARCHAR(32),
  outcome       VARCHAR(16)  NOT NULL DEFAULT 'SUCCESS',
  detail_json   JSONB,
  activity_at   TIMESTAMPTZ  NOT NULL
);
CREATE INDEX IF NOT EXISTS staff_activity_staff_idx ON staff_activity (staff_id, activity_at);
CREATE OR REPLACE RULE staff_activity_no_update AS ON UPDATE TO staff_activity DO INSTEAD NOTHING;
CREATE OR REPLACE RULE staff_activity_no_delete AS ON DELETE TO staff_activity DO INSTEAD NOTHING;
