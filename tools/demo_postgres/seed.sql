-- Create repeatable sample customer, order, and payment records.
CREATE SCHEMA IF NOT EXISTS triax_demo;
CREATE TABLE IF NOT EXISTS triax_demo.customers (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS triax_demo.orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES triax_demo.customers(id),
    status TEXT NOT NULL,
    total NUMERIC(10, 2) NOT NULL
);
CREATE TABLE IF NOT EXISTS triax_demo.payments (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES triax_demo.orders(id),
    status TEXT NOT NULL,
    amount NUMERIC(10, 2) NOT NULL
);
INSERT INTO triax_demo.customers (id, email, name) VALUES
    (1, 'buyer@example.com', 'Sample Buyer'), (2, 'alex@example.com', 'Alex Sample')
ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email, name = EXCLUDED.name;
INSERT INTO triax_demo.orders (id, customer_id, status, total) VALUES
    (1001, 1, 'shipped', 42.50), (1002, 2, 'processing', 19.00)
ON CONFLICT (id) DO UPDATE SET customer_id = EXCLUDED.customer_id, status = EXCLUDED.status, total = EXCLUDED.total;
INSERT INTO triax_demo.payments (id, order_id, status, amount) VALUES
    (2001, 1001, 'paid', 42.50), (2002, 1002, 'paid', 19.00)
ON CONFLICT (id) DO UPDATE SET order_id = EXCLUDED.order_id, status = EXCLUDED.status, amount = EXCLUDED.amount;

CREATE OR REPLACE VIEW triax_demo.orders_by_customer AS
SELECT customers.email, orders.id, orders.status, orders.total
FROM triax_demo.orders JOIN triax_demo.customers ON orders.customer_id = customers.id;
