-- Runs automatically the FIRST time the Postgres container starts with an empty volume.

-- What the store sells and how many are left. inventory-svc owns this table.
CREATE TABLE products (
    sku    TEXT PRIMARY KEY,                    -- e.g. 'SKU-001'
    name   TEXT NOT NULL,
    stock  INTEGER NOT NULL CHECK (stock >= 0)  -- the database itself refuses negative stock
);

-- Every order placed. orders-api owns this table.
CREATE TABLE orders (
    id          BIGSERIAL PRIMARY KEY,          -- auto-incrementing id
    sku         TEXT NOT NULL REFERENCES products(sku),  -- must be a real product
    qty         INTEGER NOT NULL CHECK (qty > 0),
    status      TEXT NOT NULL,                  -- 'confirmed' or 'rejected'
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX orders_created_at_idx ON orders (created_at);

-- Sample catalog. Stock is high so load-gen can run for a long time
-- without selling out.
INSERT INTO products (sku, name, stock) VALUES
    ('SKU-001', 'Mechanical keyboard',   100000),
    ('SKU-002', 'Wireless mouse',        100000),
    ('SKU-003', '27-inch monitor',        50000),
    ('SKU-004', 'USB-C hub',             100000),
    ('SKU-005', 'Laptop stand',           80000),
    ('SKU-006', 'Noise-cancelling headphones', 40000),
    ('SKU-007', 'Webcam',                 60000),
    ('SKU-008', 'Desk lamp',              90000);
