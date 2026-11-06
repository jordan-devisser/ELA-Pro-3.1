-- =============================================================================
-- 0007 -- subscription plan limits, monthly/annual plans, subscription dates
-- =============================================================================
-- Plans now hold every limit the app enforces. A null limit means unlimited.
--
-- Every subscription is stored as one row per subscription month (Free included),
-- and the current row is the one where start_date <= now < end_date. Quotas are
-- counted within that row's window. An annual plan is paid once for 12 rows.

BEGIN;

-- -----------------------------------------------------------------------------
-- 1. subscription_plans
-- -----------------------------------------------------------------------------

-- Currency is the payment platform's concern. Prices are AUD.
ALTER TABLE subscription_plans DROP COLUMN currency;

-- Limits are per subscription month, not per billing period: an annual plan
-- still gets its allowance each month.
ALTER TABLE subscription_plans RENAME COLUMN submissions_per_period TO submissions_per_month;

ALTER TABLE subscription_plans
  ADD COLUMN reviews_per_month SMALLINT, -- included human reviews; null = unlimited
  ADD COLUMN extra_review_price NUMERIC(12, 2), -- price of one extra review; null = can't buy
  ADD COLUMN submission_history_limit SMALLINT, -- most recent N exams visible; null = no count limit
  ADD COLUMN submission_history_months SMALLINT, -- exams from the last N months visible; null = no time limit
  ADD COLUMN detailed_feedback BOOLEAN NOT NULL DEFAULT FALSE; -- criteria breakdown shown

ALTER TABLE subscription_plans
  ADD CONSTRAINT ck_subscription_plans_submissions CHECK (submissions_per_month IS NULL OR submissions_per_month >= 0),
  ADD CONSTRAINT ck_subscription_plans_reviews CHECK (reviews_per_month IS NULL OR reviews_per_month >= 0),
  ADD CONSTRAINT ck_subscription_plans_extra_review_price CHECK (extra_review_price IS NULL OR extra_review_price >= 0),
  ADD CONSTRAINT ck_subscription_plans_history_limit CHECK (submission_history_limit IS NULL OR submission_history_limit > 0),
  ADD CONSTRAINT ck_subscription_plans_history_months CHECK (submission_history_months IS NULL OR submission_history_months > 0);

-- Standard and Premium each come as a monthly and an annual plan with the same name.
ALTER TABLE subscription_plans DROP CONSTRAINT subscription_plans_name_key;
ALTER TABLE subscription_plans
  ADD CONSTRAINT uq_subscription_plans_name_interval UNIQUE (name, billing_interval);

-- The existing plans keep their ids (1-3), so existing subscriptions keep pointing at the right tier.
UPDATE subscription_plans
SET
  price = 0.00, billing_interval = 'month', interval_count = 1,
  submissions_per_month = 2, reviews_per_month = 0, extra_review_price = NULL,
  submission_history_limit = 5, submission_history_months = NULL, detailed_feedback = FALSE
WHERE id = 1; -- Free

UPDATE subscription_plans
SET
  name = 'Standard', price = 9.99, billing_interval = 'month', interval_count = 1,
  submissions_per_month = 30, reviews_per_month = 0, extra_review_price = 9.99,
  submission_history_limit = NULL, submission_history_months = 12, detailed_feedback = TRUE
WHERE id = 2; -- was Starter

UPDATE subscription_plans
SET
  name = 'Premium', price = 29.99, billing_interval = 'month', interval_count = 1,
  submissions_per_month = 100, reviews_per_month = 3, extra_review_price = 7.99,
  submission_history_limit = NULL, submission_history_months = NULL, detailed_feedback = TRUE
WHERE id = 3; -- was Pro

INSERT INTO subscription_plans (
  name, price, billing_interval, interval_count,
  submissions_per_month, reviews_per_month, extra_review_price,
  submission_history_limit, submission_history_months, detailed_feedback
)
VALUES
  ('Standard', 99.00, 'year', 1, 30, 0, 9.99, NULL, 12, TRUE),
  ('Premium', 299.00, 'year', 1, 100, 3, 7.99, NULL, NULL, TRUE);

-- -----------------------------------------------------------------------------
-- 2. subscriptions
-- -----------------------------------------------------------------------------
-- Still timestamptz: same-day plan changes need the time of day to keep rows from
-- overlapping. The index follows the rename automatically.

ALTER TABLE subscriptions RENAME COLUMN started_at TO start_date;
ALTER TABLE subscriptions RENAME COLUMN ended_at TO end_date;

-- Every row now covers one subscription month, so it always has an end. Open-ended
-- rows (Free, and the current month of paid plans) end one calendar month after they
-- started, in UTC. Postgres clamps to the end of a shorter month: 31 Jan -> 28 Feb.
UPDATE subscriptions
SET end_date = ((start_date AT TIME ZONE 'UTC') + INTERVAL '1 month') AT TIME ZONE 'UTC'
WHERE end_date IS NULL;

ALTER TABLE subscriptions ALTER COLUMN end_date SET NOT NULL;

ALTER TABLE subscriptions DROP CONSTRAINT ck_subscriptions_dates;
ALTER TABLE subscriptions
  ADD CONSTRAINT ck_subscriptions_dates CHECK (end_date > start_date);

COMMIT;