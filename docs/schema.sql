-- PartFlow database schema (design reference).
-- The Alembic migrations (migrations/versions) are the source of truth. This file is a
-- readable summary that explains the choices; update it when a migration changes a table.
-- Current through migration 0006.
--
--   suppliers 1 ──< purchase_orders 1 ──< order_lines
--   (one supplier has many orders; one order has many lines)
--   purchase_orders 1 ──< shipments, purchase_orders 1 ──< documents
--   outbox stands alone: messages waiting to be queued (it holds ids, not foreign keys)
--   suppliers 1 ──< users (supplier accounts only), users 1 ──< documents (uploader)


-- SUPPLIERS ------------------------------------------------------------------
CREATE TABLE suppliers (
    -- Primary key: unique, never NULL, never reused. IDENTITY = the database counts 1, 2, 3...
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    -- timestamptz stores an exact moment in time (UTC). Plain `timestamp` has no time zone: avoid.
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (name)
);


-- PURCHASE ORDERS ------------------------------------------------------------
CREATE TABLE purchase_orders (
    -- uuid: our app creates the id before saving, and ids are safe to expose in URLs
    -- (a counter would let anyone guess /orders/1, /orders/2, ...).
    id          uuid PRIMARY KEY,
    -- Foreign key: must point at a real supplier. No ON DELETE rule, so Postgres refuses
    -- to delete a supplier that still has orders.
    supplier_id bigint NOT NULL REFERENCES suppliers (id),
    -- A CHECK on a text column is easier to change later than a Postgres ENUM type.
    status      text NOT NULL DEFAULT 'DRAFT'
                CHECK (status IN ('DRAFT', 'CONFIRMED', 'CANCELLED')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);


-- ORDER LINES ----------------------------------------------------------------
CREATE TABLE order_lines (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- A line cannot exist without its order, so deleting an order deletes its lines.
    order_id    uuid NOT NULL REFERENCES purchase_orders (id) ON DELETE CASCADE,
    -- The same rules as our Pydantic model. The database is the last line of defence:
    -- a bug or a manual SQL fix still cannot store bad data.
    part_number text NOT NULL
                CHECK (part_number ~ '^[A-Z0-9-]+$' AND length(part_number) BETWEEN 1 AND 64),
    quantity    integer NOT NULL CHECK (quantity > 0 AND quantity <= 1000000)
);


-- INDEXES --------------------------------------------------------------------
-- Postgres indexes primary keys and UNIQUE columns automatically, but NOT foreign keys.
-- Without these, "all orders of supplier 7" or "all lines of order X" scans the whole table.
CREATE INDEX ix_purchase_orders_supplier_id ON purchase_orders (supplier_id);
CREATE INDEX ix_order_lines_order_id        ON order_lines (order_id);

-- Serves GET /orders (newest/oldest first, paged). `id` breaks ties between equal timestamps.
CREATE INDEX ix_purchase_orders_created_at  ON purchase_orders (created_at, id);


-- SHIPMENTS (added in session 3.4, migration 0002) ---------------------------
CREATE TABLE shipments (
    id          uuid PRIMARY KEY,
    order_id    uuid NOT NULL REFERENCES purchase_orders (id),
    -- UNIQUE = idempotency key: the same notice twice can never create two rows.
    tracking_no text NOT NULL UNIQUE,
    -- RECEIVED when the API accepts the notice; the worker then sets CONFIRMED or REJECTED.
    -- (Migration 0004 replaced the first draft: RECEIVED, IN_TRANSIT, DELIVERED.)
    status      text NOT NULL DEFAULT 'RECEIVED'
                CHECK (status IN ('RECEIVED', 'CONFIRMED', 'REJECTED')),
    -- jsonb: the notice exactly as the supplier sent it (formats vary), queryable and indexable.
    raw_notice  jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_shipments_order_id ON shipments (order_id);


-- USERS (added in migration 0003) --------------------------------------------
CREATE TABLE users (
    id            uuid PRIMARY KEY,
    -- UNIQUE + lowercase check: "Ann@x.com" and "ann@x.com" cannot be two accounts.
    email         text NOT NULL UNIQUE CHECK (email = lower(email)),
    -- Only a password hash is stored, never the password.
    password_hash text NOT NULL,
    role          text NOT NULL CHECK (role IN ('buyer', 'supplier', 'admin')),
    supplier_id   bigint REFERENCES suppliers (id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    -- A supplier user must belong to a supplier; buyers and admins must not.
    CHECK ((role = 'supplier') = (supplier_id IS NOT NULL))
);


-- DOCUMENTS (added in migration 0005) ----------------------------------------
-- Metadata only. The file itself lives in S3; clients upload and download through
-- short-lived presigned links.
CREATE TABLE documents (
    id           uuid PRIMARY KEY,
    order_id     uuid NOT NULL REFERENCES purchase_orders (id),
    uploaded_by  uuid NOT NULL REFERENCES users (id),
    filename     text NOT NULL CHECK (char_length(filename) BETWEEN 1 AND 255),
    content_type text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_documents_order_id ON documents (order_id);


-- OUTBOX (added in migration 0006) -------------------------------------------
-- "Transactional outbox": a message waiting to be sent to the queue. It is inserted in the SAME
-- transaction as the shipment it announces, so the two exist together or not at all. The relay
-- (`run-relay`) sends unsent rows to SQS and sets sent_at.
CREATE TABLE outbox (
    id         uuid PRIMARY KEY,
    payload    jsonb NOT NULL,          -- ids and tracking number only, no personal data
    created_at timestamptz NOT NULL DEFAULT now(),
    sent_at    timestamptz               -- NULL = still waiting
);
-- Partial index: only the waiting rows, so it stays small however many have been sent.
CREATE INDEX ix_outbox_unsent ON outbox (created_at) WHERE sent_at IS NULL;
