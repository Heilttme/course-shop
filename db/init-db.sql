\getenv api_password API_DB_PASSWORD
\getenv worker_password WORKER_DB_PASSWORD
\getenv metrics_password METRICS_DB_PASSWORD

SELECT format('CREATE DATABASE %I', 'shop')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'shop') \gexec
\connect shop
BEGIN;
\i /schema.sql
SELECT format('CREATE ROLE %I LOGIN', name)
FROM (VALUES ('shop_api'), ('shop_worker'), ('shop_monitor')) AS roles(name)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name) \gexec
ALTER ROLE shop_api PASSWORD :'api_password';
ALTER ROLE shop_worker PASSWORD :'worker_password';
ALTER ROLE shop_monitor PASSWORD :'metrics_password';
GRANT CONNECT ON DATABASE shop TO shop_api, shop_worker;
GRANT USAGE ON SCHEMA public TO shop_api, shop_worker;
GRANT pg_monitor TO shop_monitor;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO shop_api;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO shop_api;
GRANT SELECT ON orders, order_items TO shop_worker;
GRANT UPDATE(status, document_name) ON orders TO shop_worker;
GRANT INSERT ON audit TO shop_worker;
GRANT USAGE ON SEQUENCE audit_id_seq TO shop_worker;
COMMIT;
