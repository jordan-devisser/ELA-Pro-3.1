-- =============================================================================
-- 0006 -- submissions.status
-- =============================================================================

BEGIN;

ALTER TABLE submissions
  ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'open'
    CHECK (status IN ('open', 'submitted', 'abandoned'));

-- Backfill: any exam that already has a submitted_at was submitted.
UPDATE submissions SET status = 'submitted' WHERE submitted_at IS NOT NULL;

-- status and submitted_at must always agree.
ALTER TABLE submissions
  ADD CONSTRAINT ck_submissions_status CHECK (
    (status = 'submitted' AND submitted_at IS NOT NULL)
    OR (status IN ('open', 'abandoned') AND submitted_at IS NULL)
  );

-- One open exam per student now means status = 'open'. Abandoned exams have no
-- submitted_at either, so the old WHERE submitted_at IS NULL would wrongly count them.
DROP INDEX ux_submissions_one_open;
CREATE UNIQUE INDEX ux_submissions_one_open ON submissions (user_id) WHERE status = 'open';

COMMIT;