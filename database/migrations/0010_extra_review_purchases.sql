-- =============================================================================
-- 0010 -- extra teacher reviews
-- =============================================================================
-- A Student who has used their plan's teacher reviews for the month can buy an
-- extra one when they request a review. Each row is one extra review, bought for
-- the exam it was requested on. Nothing is charged yet: the price is recorded so a
-- payment step can be added later.
--
-- Extras count towards the usage month they were bought in. If the review is
-- cancelled, the extra stays available for the rest of that month.

BEGIN;

CREATE TABLE extra_review_purchases (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users (id),
  subscription_id BIGINT NOT NULL REFERENCES subscriptions (id), -- the term it was bought in
  submission_id BIGINT NOT NULL REFERENCES submissions (id), -- the exam it was bought for
  price NUMERIC(12, 2) NOT NULL CHECK (price >= 0), -- the plan's extra_review_price at the time
  purchased_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_extra_review_purchases_user ON extra_review_purchases (user_id, purchased_at);

CREATE TRIGGER trg_audit_extra_review_purchases
AFTER INSERT OR UPDATE OR DELETE ON extra_review_purchases FOR EACH ROW
EXECUTE FUNCTION fn_audit ();

COMMIT;