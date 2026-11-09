-- =============================================================================
-- 0008 -- audit logging for exams, reviews, grades and plans
-- =============================================================================
-- 0001 already audits users, subscriptions and tasks. This adds the tables behind
-- the events the admin activity feed shows. fn_audit() records the whole row before and
-- after each change, and who made it: the API sets app.user_id once it knows who
-- is signed in (see app/db/session.py). Changes made by background workers (AI
-- grading, exam time-outs, subscription renewals) have no user.
--
-- Left out on purpose, because they change constantly or hold large text that
-- would bloat the log: submission_drafts (autosaves), grading_jobs, the essays in
-- submission_responses, and results_detail / results_annotations (the grade itself
-- is in results_overall).

BEGIN;

CREATE TRIGGER trg_audit_submissions
AFTER INSERT OR UPDATE OR DELETE ON submissions FOR EACH ROW
EXECUTE FUNCTION fn_audit ();

CREATE TRIGGER trg_audit_review_requests
AFTER INSERT OR UPDATE OR DELETE ON review_requests FOR EACH ROW
EXECUTE FUNCTION fn_audit ();

CREATE TRIGGER trg_audit_results_overall
AFTER INSERT OR UPDATE OR DELETE ON results_overall FOR EACH ROW
EXECUTE FUNCTION fn_audit ();

CREATE TRIGGER trg_audit_subscription_plans
AFTER INSERT OR UPDATE OR DELETE ON subscription_plans FOR EACH ROW
EXECUTE FUNCTION fn_audit ();

-- The activity feed reads newest first across every table.
CREATE INDEX ix_audit_log_logged_at ON audit_log (logged_at DESC);

COMMIT;