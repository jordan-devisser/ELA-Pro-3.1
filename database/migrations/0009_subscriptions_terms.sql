-- =============================================================================
-- 0009 -- one subscription row per billing term
-- =============================================================================
-- 0007 stored an annual plan as 12 monthly rows. A row now covers a whole billing
-- term instead: one month for monthly plans (and Free), twelve for annual plans.
-- Quotas are still monthly, counted in months from the term's start_date, so they
-- don't need rows of their own.
--
-- - tier ranks the plans (Free 0 < Standard 1 < Premium 2). Moving up a tier takes
--   effect straight away; any other change waits for the end of the term.
-- - scheduled_plan_id is the plan the next term starts on, for a change that is
--   waiting for the end of the term.
-- - cancelled_at on an active row means it was cancelled and ends at end_date.
--   The student then moves to Free.
-- - A user can hold at most one active subscription.

BEGIN;

-- -----------------------------------------------------------------------------
-- 1. Plan tiers
-- -----------------------------------------------------------------------------

ALTER TABLE subscription_plans ADD COLUMN tier SMALLINT;

UPDATE subscription_plans
SET tier = CASE name WHEN 'Free' THEN 0 WHEN 'Standard' THEN 1 WHEN 'Premium' THEN 2 END;

-- Fails if a plan isn't one of the three above, so a new plan can't be left without a tier
ALTER TABLE subscription_plans
  ALTER COLUMN tier SET NOT NULL,
  ADD CONSTRAINT ck_subscription_plans_tier CHECK (tier >= 0);

-- -----------------------------------------------------------------------------
-- 2. Plan changes that wait for the end of the term
-- -----------------------------------------------------------------------------

ALTER TABLE subscriptions
  ADD COLUMN scheduled_plan_id INTEGER REFERENCES subscription_plans (id),
  ADD CONSTRAINT ck_subscriptions_scheduled_plan CHECK (scheduled_plan_id IS NULL OR scheduled_plan_id <> plan_id);

-- -----------------------------------------------------------------------------
-- 3. Merge each annual term's monthly rows into one row
-- -----------------------------------------------------------------------------
-- A chain is a run of rows on the same annual plan where each starts as the one
-- before it ends. Every 12 rows of a chain is one term (all annual plans are
-- 12 months). The term keeps its first row, stretched to the end of its last.

CREATE TEMP TABLE annual_terms ON COMMIT DROP AS
WITH annual AS (
  SELECT
    s.*,
    CASE
      WHEN lag(s.end_date) OVER w = s.start_date AND lag(s.plan_id) OVER w = s.plan_id THEN 0
      ELSE 1
    END AS starts_chain
  FROM subscriptions s
  JOIN subscription_plans p ON p.id = s.plan_id
  WHERE p.billing_interval = 'year'
  WINDOW w AS (PARTITION BY s.user_id ORDER BY s.start_date, s.id)
),
chains AS (
  SELECT *, sum(starts_chain) OVER (PARTITION BY user_id ORDER BY start_date, id) AS chain
  FROM annual
),
terms AS (
  SELECT *, (row_number() OVER (PARTITION BY user_id, chain ORDER BY start_date, id) - 1) / 12 AS term
  FROM chains
)
SELECT
  (array_agg(id ORDER BY start_date, id))[1] AS keep_id,
  array_agg(id) AS ids,
  max(end_date) AS end_date,
  max(cancelled_at) AS cancelled_at,
  CASE
    WHEN bool_or(status_id = 1) THEN 1 -- still running
    WHEN bool_or(status_id = 2) THEN 2 -- cut short
    ELSE 3                             -- ran its course
  END AS status_id
FROM terms
GROUP BY user_id, chain, term
HAVING count(*) > 1;

UPDATE subscriptions s
SET end_date = t.end_date, cancelled_at = t.cancelled_at, status_id = t.status_id
FROM annual_terms t
WHERE s.id = t.keep_id;

DELETE FROM subscriptions s
USING annual_terms t
WHERE s.id = ANY (t.ids) AND s.id <> t.keep_id;

-- -----------------------------------------------------------------------------
-- 4. At most one active subscription per user
-- -----------------------------------------------------------------------------

CREATE UNIQUE INDEX uq_subscriptions_one_active ON subscriptions (user_id)
WHERE status_id = 1; -- Active

COMMIT;