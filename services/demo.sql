CREATE TABLE IF NOT EXISTS favorite_stores (
    account_id BIGINT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    store_id TEXT NOT NULL,
    PRIMARY KEY (account_id, store_id)
);
CREATE TABLE IF NOT EXISTS daily_menu_passes (
    account_id BIGINT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    dish TEXT NOT NULL,
    pass_day TEXT NOT NULL,
    PRIMARY KEY (account_id, dish)
);
CREATE TABLE IF NOT EXISTS demo_addresses (
    account_id BIGINT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    address TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS demo_orders (
    account_id BIGINT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    order_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    store_name TEXT NOT NULL,
    address TEXT NOT NULL,
    lines TEXT NOT NULL,
    total INTEGER NOT NULL,
    created_at BIGINT NOT NULL,
    PRIMARY KEY (account_id, order_id)
);
CREATE INDEX IF NOT EXISTS demo_orders_history ON demo_orders (account_id, created_at);
CREATE TABLE IF NOT EXISTS repeat_settings (
    account_id BIGINT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    enabled INTEGER NOT NULL CHECK (enabled IN (0,1))
);
CREATE TABLE IF NOT EXISTS repeat_dishes (
    account_id BIGINT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    dish TEXT NOT NULL,
    PRIMARY KEY (account_id, dish)
);
