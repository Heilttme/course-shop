CREATE TABLE IF NOT EXISTS users (
 id BIGSERIAL PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
 password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'customer' CONSTRAINT users_role_v2_check CHECK(role IN ('customer','admin','monitor')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
DO $$
BEGIN
 IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='users'::regclass AND conname='users_role_check') THEN
  ALTER TABLE users DROP CONSTRAINT users_role_check,
   ADD CONSTRAINT users_role_v2_check CHECK(role IN ('customer','admin','monitor'));
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
 id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL, category TEXT NOT NULL,
 price_cents INTEGER NOT NULL CHECK(price_cents>0 AND price_cents<=100000000),
 art TEXT NOT NULL DEFAULT 'notebook', color TEXT NOT NULL DEFAULT '#b5c4b1',
 active BOOLEAN NOT NULL DEFAULT true, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS orders (
 id UUID PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id),
 idempotency_key UUID NOT NULL, total_cents INTEGER NOT NULL CHECK(total_cents>0),
 status TEXT NOT NULL DEFAULT 'accepted' CHECK(status IN ('accepted','document_ready')),
 recipient TEXT NOT NULL, contact TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
 document_name TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(user_id,idempotency_key)
);
CREATE TABLE IF NOT EXISTS order_items (
 id BIGSERIAL PRIMARY KEY, order_id UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
 product_id BIGINT NOT NULL, name TEXT NOT NULL, price_cents INTEGER NOT NULL CHECK(price_cents>0),
 quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 50)
);
CREATE TABLE IF NOT EXISTS outbox (
 id BIGSERIAL PRIMARY KEY, order_id UUID UNIQUE NOT NULL REFERENCES orders(id),
 published_at TIMESTAMPTZ, attempts INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orders_user_created ON orders(user_id,created_at DESC);
CREATE INDEX IF NOT EXISTS outbox_pending ON outbox(id) WHERE published_at IS NULL;
CREATE TABLE IF NOT EXISTS audit (
 id BIGSERIAL PRIMARY KEY, event TEXT NOT NULL, user_id BIGINT, detail TEXT NOT NULL DEFAULT '',
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
