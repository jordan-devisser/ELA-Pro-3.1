-- =============================================================================
-- 0004 -- teacher review requests, one-open-exam index, drop client_saved_at
-- =============================================================================

BEGIN;

-- -----------------------------------------------------------------------------
-- 1. submission_drafts: client_saved_at was never used. server_saved_at is the
--    only clock we trust for autosave ordering.
-- -----------------------------------------------------------------------------

ALTER TABLE submission_drafts DROP COLUMN client_saved_at;

-- -----------------------------------------------------------------------------
-- 2. submissions: a student can only have one open exam at a time.
--    (Backstop for the advisory lock in begin_submission_for_student.)
-- -----------------------------------------------------------------------------

CREATE UNIQUE INDEX ux_submissions_one_open ON submissions (user_id) WHERE submitted_at IS NULL;

-- -----------------------------------------------------------------------------
-- 3. review_requests: one row per task. Requested per exam, so the API
--    inserts two rows at once.
-- -----------------------------------------------------------------------------

CREATE TABLE review_requests (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  response_id BIGINT NOT NULL REFERENCES submission_responses (id) ON DELETE CASCADE,
  assigned_to BIGINT NOT NULL REFERENCES users (id), -- teacher whose queue it's in; can be reassigned
  status VARCHAR(20) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'cancelled')),
  requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  student_comment TEXT, -- optional note from the student about this task
  closed_at TIMESTAMPTZ, -- when completed or cancelled
  result_id BIGINT REFERENCES results_overall (id), -- the teacher's revision that answered it
  CONSTRAINT ck_review_requests_state CHECK (
    (status = 'pending' AND closed_at IS NULL AND result_id IS NULL)
    OR (status = 'completed' AND closed_at IS NOT NULL AND result_id IS NOT NULL)
    OR (status = 'cancelled' AND closed_at IS NOT NULL AND result_id IS NULL)
  ),
  CONSTRAINT ck_review_requests_comment CHECK (
    student_comment IS NULL
    OR char_length(btrim(student_comment)) BETWEEN 1 AND 1000
  ),
  CONSTRAINT ck_review_requests_order CHECK (closed_at IS NULL OR closed_at >= requested_at)
);

-- Stops double-clicks creating two pending requests for the same task.
CREATE UNIQUE INDEX ux_review_requests_one_pending ON review_requests (response_id) WHERE status = 'pending';
-- A task's request history, newest first.
CREATE INDEX ix_review_requests_response ON review_requests (response_id, requested_at DESC);
-- A teacher's open queue, oldest first.
CREATE INDEX ix_review_requests_queue ON review_requests (assigned_to, requested_at) WHERE status = 'pending';

COMMIT;