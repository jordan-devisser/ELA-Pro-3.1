-- =============================================================================
-- ELA Pro -- initial schema
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS citext;

CREATE EXTENSION IF NOT EXISTS vector;

-- =============================================================================
-- 1. Reference data
-- =============================================================================

CREATE TABLE countries (
  code CHAR(3) PRIMARY KEY, -- ISO 3166-1 alpha-3
  name VARCHAR(100) NOT NULL UNIQUE
);

CREATE TABLE user_roles (
  id INTEGER PRIMARY KEY,
  name VARCHAR(50) NOT NULL UNIQUE
);

CREATE TABLE subscription_statuses (
  id INTEGER PRIMARY KEY,
  name VARCHAR(50) NOT NULL UNIQUE,
  sort_order SMALLINT NOT NULL
);

CREATE TABLE task_types (
  id INTEGER PRIMARY KEY,
  name VARCHAR(50) NOT NULL UNIQUE,
  task_number SMALLINT NOT NULL CHECK (task_number IN (1, 2)),
  min_words SMALLINT NOT NULL CHECK (min_words > 0),
  time_limit_mins SMALLINT NOT NULL CHECK (time_limit_mins > 0)
);

CREATE TABLE results_criteria (
  id INTEGER PRIMARY KEY,
  name VARCHAR(50) NOT NULL UNIQUE,
  sort_order SMALLINT NOT NULL
);

CREATE TABLE subscription_plans (
  id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name VARCHAR(50) NOT NULL UNIQUE,
  price NUMERIC(12, 2) NOT NULL CHECK (price >= 0),
  currency CHAR(3) NOT NULL DEFAULT 'AUD' CHECK (currency = 'AUD'),
  billing_interval VARCHAR(10) NOT NULL CHECK (billing_interval IN ('month', 'year', 'once')),
  interval_count SMALLINT NOT NULL DEFAULT 1 CHECK (interval_count > 0),
  submissions_per_period SMALLINT, -- null = unlimited
  is_active BOOLEAN NOT NULL DEFAULT TRUE
);

-- =============================================================================
-- 2. Identity and access
-- =============================================================================

CREATE TABLE users (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email citext NOT NULL UNIQUE, -- case-insensitive
  first_name VARCHAR(50) NOT NULL,
  last_name VARCHAR(50) NOT NULL,
  country_code CHAR(3) REFERENCES countries (code),
  birth_year SMALLINT CHECK (birth_year BETWEEN 1900 AND 2100),
  birth_month SMALLINT CHECK (birth_month BETWEEN 1 AND 12),
  role_id INTEGER NOT NULL REFERENCES user_roles (id),
  locale VARCHAR(10) NOT NULL DEFAULT 'en-AU', -- formatting only
  timezone VARCHAR(50) NOT NULL DEFAULT 'UTC', -- IANA name
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_by BIGINT REFERENCES users (id),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_by BIGINT REFERENCES users (id)
);

CREATE TABLE user_identities (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  provider VARCHAR(30) NOT NULL, -- 'google','microsoft','local'
  provider_subject VARCHAR(255) NOT NULL, -- the 'sub' claim
  password_hash TEXT, -- only for provider='local'
  linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_user_identities UNIQUE (provider, provider_subject)
);

CREATE TABLE sessions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ,
  ip_address inet,
  user_agent TEXT
);

-- =============================================================================
-- 3. Subscriptions
-- =============================================================================

CREATE TABLE subscriptions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users (id),
  plan_id INTEGER NOT NULL REFERENCES subscription_plans (id),
  status_id INTEGER NOT NULL REFERENCES subscription_statuses (id),
  started_at TIMESTAMPTZ NOT NULL,
  ended_at TIMESTAMPTZ,
  cancelled_at TIMESTAMPTZ, -- when they chose to cancel
  CONSTRAINT ck_subscriptions_dates CHECK (
    ended_at IS NULL
    OR ended_at > started_at
  )
);

-- =============================================================================
-- 4. Content and submissions
-- =============================================================================

CREATE TABLE tasks (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  task_type_id INTEGER NOT NULL REFERENCES task_types (id),
  instruction TEXT NOT NULL,
  image_url TEXT, -- Academic Task 1 stimulus
  prompt_embedding vector (384),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_by BIGINT REFERENCES users (id),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_by BIGINT REFERENCES users (id)
);

CREATE TABLE submissions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users (id),
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  submitted_at TIMESTAMPTZ,
  CONSTRAINT ck_submissions_order CHECK (
    submitted_at IS NULL
    OR submitted_at >= started_at
  )
);

CREATE TABLE submission_responses (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  submission_id BIGINT NOT NULL REFERENCES submissions (id) ON DELETE CASCADE,
  task_id BIGINT NOT NULL REFERENCES tasks (id),
  response_text TEXT NOT NULL,
  word_count INTEGER NOT NULL CHECK (word_count >= 0),
  duration_sec INTEGER CHECK (duration_sec >= 0),
  -- Stops the same prompt being answered twice in one sitting.
  CONSTRAINT uq_submission_responses UNIQUE (submission_id, task_id)
);

CREATE TABLE submission_drafts (
  submission_id BIGINT NOT NULL REFERENCES submissions (id) ON DELETE CASCADE,
  task_id BIGINT NOT NULL REFERENCES tasks (id),
  draft_text TEXT NOT NULL,
  word_count INTEGER NOT NULL DEFAULT 0,
  client_saved_at TIMESTAMPTZ NOT NULL, -- user's machine clock
  server_saved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (submission_id, task_id)
);

-- =============================================================================
-- 5. Grading queue (transactional outbox)
-- =============================================================================

CREATE TABLE grading_jobs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  response_id BIGINT NOT NULL REFERENCES submission_responses (id) ON DELETE CASCADE,
  status VARCHAR(20) NOT NULL DEFAULT 'pending' CHECK (
    status IN (
      'pending',
      'running',
      'succeeded',
      'failed',
      'dead'
    )
  ),
  attempt_count SMALLINT NOT NULL DEFAULT 0,
  max_attempts SMALLINT NOT NULL DEFAULT 5,
  next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  locked_by VARCHAR(100), -- worker id, for debugging
  locked_at TIMESTAMPTZ,
  last_error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at TIMESTAMPTZ,
  CONSTRAINT uq_grading_jobs_response UNIQUE (response_id)
);

-- =============================================================================
-- 6. Results
-- =============================================================================

CREATE TABLE results_overall (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  response_id BIGINT NOT NULL REFERENCES submission_responses (id) ON DELETE CASCADE,
  revision SMALLINT NOT NULL DEFAULT 1 CHECK (revision >= 1),
  grader_type VARCHAR(10) NOT NULL CHECK (grader_type IN ('ai', 'human')),
  graded_by BIGINT REFERENCES users (id), -- null when grader_type='ai'
  overall_band NUMERIC(2, 1) NOT NULL CHECK (
    overall_band BETWEEN 0 AND 9
    AND (overall_band * 2) = floor(overall_band * 2)
  ),
  feedback_summary TEXT,
  graded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_results_overall UNIQUE (response_id, revision),
  CONSTRAINT ck_results_overall_grader CHECK (
    (
      grader_type = 'ai'
      AND graded_by IS NULL
    )
    OR (
      grader_type = 'human'
      AND graded_by IS NOT NULL
    )
  )
);

CREATE TABLE results_detail (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  overall_id BIGINT NOT NULL REFERENCES results_overall (id) ON DELETE CASCADE,
  criteria_id INTEGER NOT NULL REFERENCES results_criteria (id),
  band NUMERIC(2, 1) NOT NULL CHECK (
    band BETWEEN 0 AND 9
    AND (band * 2) = floor(band * 2)
  ),
  comment TEXT,
  CONSTRAINT uq_results_detail UNIQUE (overall_id, criteria_id)
);

CREATE TABLE results_annotations (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  detail_id BIGINT NOT NULL REFERENCES results_detail (id) ON DELETE CASCADE,
  start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
  end_offset INTEGER NOT NULL,
  quoted_text TEXT NOT NULL,
  feedback TEXT NOT NULL,
  CONSTRAINT ck_results_annotations_span CHECK (end_offset > start_offset)
);

-- =============================================================================
-- 7. Retrieval
-- =============================================================================

CREATE TABLE exemplars (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  task_type_id INTEGER NOT NULL REFERENCES task_types (id),
  prompt TEXT NOT NULL,
  response TEXT NOT NULL,
  feedback_summary TEXT,
  overall_band NUMERIC(2, 1) NOT NULL CHECK (
    overall_band BETWEEN 0 AND 9
    AND (overall_band * 2) = floor(overall_band * 2)
  ),
  content_hash CHAR(64) NOT NULL UNIQUE,
  prompt_embedding vector (384),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE retrieval_log (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  job_id BIGINT NOT NULL REFERENCES grading_jobs (id) ON DELETE CASCADE,
  exemplar_id BIGINT NOT NULL REFERENCES exemplars (id),
  rank SMALLINT NOT NULL CHECK (rank >= 1),
  distance REAL NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_retrieval_log UNIQUE (job_id, rank)
);

-- =============================================================================
-- 8. Audit
-- =============================================================================

CREATE TABLE audit_log (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  table_name VARCHAR(100) NOT NULL, -- which table changed
  record_id BIGINT NOT NULL, -- that table's PK
  action VARCHAR(50) NOT NULL CHECK (action IN ('insert', 'update', 'delete')),
  old_data JSONB,
  new_data JSONB,
  logged_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  logged_by BIGINT REFERENCES users (id), -- null for workers
  CONSTRAINT ck_audit_log_payload CHECK (
    (
      action = 'insert'
      AND old_data IS NULL
      AND new_data IS NOT NULL
    )
    OR (
      action = 'update'
      AND old_data IS NOT NULL
      AND new_data IS NOT NULL
    )
    OR (
      action = 'delete'
      AND old_data IS NOT NULL
      AND new_data IS NULL
    )
  )
);

-- =============================================================================
-- 9. Indexes
-- =============================================================================

CREATE INDEX ix_grading_jobs_claimable ON grading_jobs (next_attempt_at) WHERE status = 'pending';
CREATE INDEX ix_users_role ON users (role_id);
CREATE INDEX ix_users_country ON users (country_code);
CREATE INDEX ix_user_identities_user ON user_identities (user_id);
CREATE INDEX ix_sessions_user_active ON sessions (user_id) WHERE revoked_at IS NULL;
CREATE INDEX ix_subscriptions_user ON subscriptions (user_id, started_at DESC);
CREATE INDEX ix_subscriptions_plan ON subscriptions (plan_id);
CREATE INDEX ix_tasks_type_active ON tasks (task_type_id) WHERE is_active;
CREATE INDEX ix_submissions_user ON submissions (user_id, started_at DESC);
CREATE INDEX ix_submission_responses_sub ON submission_responses (submission_id);
CREATE INDEX ix_submission_responses_task ON submission_responses (task_id);
CREATE INDEX ix_submission_drafts_task ON submission_drafts (task_id);
CREATE INDEX ix_results_overall_response ON results_overall (response_id, revision DESC);
CREATE INDEX ix_results_overall_grader ON results_overall (graded_by);
CREATE INDEX ix_results_detail_overall ON results_detail (overall_id);
CREATE INDEX ix_results_detail_criteria ON results_detail (criteria_id);
CREATE INDEX ix_results_annotations_detail ON results_annotations (detail_id);
CREATE INDEX ix_exemplars_type_active ON exemplars (task_type_id) WHERE is_active;
CREATE INDEX ix_retrieval_log_exemplar ON retrieval_log (exemplar_id);
CREATE INDEX ix_audit_log_record ON audit_log (table_name, record_id, logged_at DESC);

-- Build these AFTER loading the exemplar corpus.
CREATE INDEX ix_exemplars_embedding ON exemplars USING hnsw (prompt_embedding vector_cosine_ops);
CREATE INDEX ix_tasks_embedding ON tasks USING hnsw (prompt_embedding vector_cosine_ops);

-- =============================================================================
-- 10. Audit trigger
-- =============================================================================

CREATE OR REPLACE FUNCTION fn_audit () RETURNS trigger AS $$
DECLARE
  v_user bigint := nullif(current_setting('app.user_id', true), '')::bigint;
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO audit_log (table_name, record_id, action, old_data, new_data, logged_by)
    VALUES (TG_TABLE_NAME, NEW.id, 'insert', NULL, to_jsonb(NEW), v_user);
    RETURN NEW;

  ELSIF TG_OP = 'UPDATE' THEN
    -- Skip no-op updates so the log records real changes only.
    IF to_jsonb(OLD) = to_jsonb(NEW) THEN
      RETURN NEW;
    END IF;
    INSERT INTO audit_log (table_name, record_id, action, old_data, new_data, logged_by)
    VALUES (TG_TABLE_NAME, NEW.id, 'update', to_jsonb(OLD), to_jsonb(NEW), v_user);
    RETURN NEW;

  ELSE
    INSERT INTO audit_log (table_name, record_id, action, old_data, new_data, logged_by)
    VALUES (TG_TABLE_NAME, OLD.id, 'delete', to_jsonb(OLD), NULL, v_user);
    RETURN OLD;
  END IF;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_users
AFTER INSERT OR UPDATE OR DELETE ON users FOR EACH ROW
EXECUTE FUNCTION fn_audit ();

CREATE TRIGGER trg_audit_subscriptions
AFTER INSERT OR UPDATE OR DELETE ON subscriptions FOR EACH ROW
EXECUTE FUNCTION fn_audit ();

CREATE TRIGGER trg_audit_tasks
AFTER INSERT OR UPDATE OR DELETE ON tasks FOR EACH ROW
EXECUTE FUNCTION fn_audit ();

-- =============================================================================
-- 11. Seed data
-- =============================================================================

-- Seed User Roles
INSERT INTO
  user_roles (id, name)
VALUES
  (1, 'Student'),
  (2, 'Teacher'),
  (3, 'Administrator');

-- Seed Subscription Statuses
INSERT INTO
  subscription_statuses (id, name, sort_order)
VALUES
  (1, 'Active', 1),
  (2, 'Cancelled', 2),
  (3, 'Expired', 3);

-- Seed Results Criteria
INSERT INTO
  results_criteria (id, name, sort_order)
VALUES
  (1, 'Task Response', 1),
  (2, 'Coherence and Cohesion', 2),
  (3, 'Lexical Resource', 3),
  (4, 'Grammatical Range and Accuracy', 4);

-- Seed Task Types
INSERT INTO
  task_types (id, name, task_number, min_words, time_limit_mins)
VALUES
  (1, 'Academic Task 1', 1, 150, 20),
  (2, 'Academic Task 2', 2, 250, 40),
  (3, 'General Task 1', 1, 150, 20),
  (4, 'General Task 2', 2, 250, 40);

-- Seed Subscription Plans
INSERT INTO
  subscription_plans (
    name,
    price,
    currency,
    billing_interval,
    interval_count,
    submissions_per_period
  )
VALUES
  ('Free', 0.00, 'AUD', 'month', 1, 3),
  ('Starter', 9.99, 'AUD', 'month', 1, 30),
  ('Pro', 19.99, 'AUD', 'month', 1, NULL);