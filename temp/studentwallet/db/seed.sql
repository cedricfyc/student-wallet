-- Optional demo data so you have something to query while implementing tools.
-- Run once, after the schema:  psql "$DATABASE_URL" -f db/seed.sql
-- Creates student 1 with account 1 (matches STUDENT_ID / ACCOUNT_ID defaults).

INSERT INTO students (id, name, email) VALUES (1, 'Demo Student', 'demo@example.com')
ON CONFLICT DO NOTHING;

INSERT INTO accounts (id, student_id, currency, opening_balance, overdraft_limit)
VALUES (1, 1, 'EUR', 850.00, 200.00)
ON CONFLICT DO NOTHING;

INSERT INTO categories (name, is_essential) VALUES
  ('Rent', TRUE), ('Groceries', TRUE), ('Transport', TRUE),
  ('Food', FALSE), ('Fun', FALSE), ('Subscriptions', FALSE), ('Study', TRUE), ('Salary', FALSE)
ON CONFLICT DO NOTHING;

-- Dates are relative to "now" so the data always looks recent.
INSERT INTO transactions (account_id, kind, amount, category_id, merchant, occurred_at) VALUES
  (1, 'income',  620.00, (SELECT id FROM categories WHERE name='Salary'),    'Part-time job',  now() - interval '20 days'),
  (1, 'expense', 420.00, (SELECT id FROM categories WHERE name='Rent'),      'Landlord',       now() - interval '18 days'),
  (1, 'expense',  64.30, (SELECT id FROM categories WHERE name='Groceries'), 'Rewe',          now() - interval '6 days'),
  (1, 'expense',  12.50, (SELECT id FROM categories WHERE name='Food'),      'Mensa',          now() - interval '2 days'),
  (1, 'expense',   4.20, (SELECT id FROM categories WHERE name='Food'),      'Bakery',         now() - interval '3 hours'),
  (1, 'expense',  49.00, (SELECT id FROM categories WHERE name='Transport'), 'Deutschlandticket', now() - interval '9 days'),
  (1, 'expense',  18.00, (SELECT id FROM categories WHERE name='Fun'),       'Cinema',         now() - interval '4 days');

INSERT INTO recurring_expenses (account_id, name, amount, category_id, frequency, next_due_date) VALUES
  (1, 'Spotify', 5.99,  (SELECT id FROM categories WHERE name='Subscriptions'), 'monthly', current_date + 9),
  (1, 'Netflix', 12.99, (SELECT id FROM categories WHERE name='Subscriptions'), 'monthly', current_date + 14),
  (1, 'Gym',     19.90, (SELECT id FROM categories WHERE name='Fun'),           'monthly', current_date + 3);

INSERT INTO budgets (account_id, category_id, period, amount) VALUES
  (1, (SELECT id FROM categories WHERE name='Food'),      to_char(now(), 'YYYY-MM'), 120.00),
  (1, (SELECT id FROM categories WHERE name='Fun'),       to_char(now(), 'YYYY-MM'),  60.00),
  (1, (SELECT id FROM categories WHERE name='Groceries'), to_char(now(), 'YYYY-MM'), 200.00)
ON CONFLICT DO NOTHING;
