-- =============================================================================
-- 0005 -- only one review request per exam
-- =============================================================================
-- Client rule: one review request per exam, in line with IELTS.
-- Requests are stored per task, and the API always creates and cancels both task
-- rows together, so one active (not cancelled) row per task = one per exam.
-- A cancelled request does not use up the allowance.

BEGIN;

DROP INDEX ux_review_requests_one_pending;

CREATE UNIQUE INDEX ux_review_requests_one_active ON review_requests (response_id) WHERE status <> 'cancelled';

COMMIT;