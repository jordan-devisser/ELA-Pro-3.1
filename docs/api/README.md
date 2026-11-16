# ELA Pro backend API

The backend in [`services/api`](../../services/api) is a synchronous FastAPI application that provides authentication and user synchronisation, role-specific exam workflows, subscription enforcement, AI grading, teacher reviews, administration, reporting, and health checks. It persists application state in PostgreSQL through SQLAlchemy and runs three background workers inside the API process.

All application routes use the `/api/v1` prefix. FastAPI's generated documentation is served outside that prefix:

- Open **`<api>/docs`** for the interactive Swagger UI. This is the authoritative reference for complete request and response schemas, field constraints, query and path parameters, response codes, and the "Try it out" interface for every endpoint.
- Fetch **`<api>/openapi.json`** for the machine-readable OpenAPI document.

For local development, `<api>` is normally `http://localhost:8000`. The checked-in [Postman collection](./postman/README.md) is another convenient way to exercise the local API.

## Folder structure

```text
services/api/
├── app/
│   ├── main.py                 # FastAPI construction, middleware, routers and worker lifecycle
│   ├── api/routes/             # Thin HTTP controllers grouped by feature and role
│   ├── core/                   # Authentication, settings, Gemini client, prompts and grading rules
│   ├── db/session.py           # Engine, request-scoped sessions and audit actor propagation
│   ├── models/tables.py        # SQLAlchemy mappings for the PostgreSQL schema
│   ├── schemas/                # Pydantic request and response contracts
│   ├── services/               # Business logic, transactions, queries and report generation
│   ├── workers/                # In-process grading, timeout and subscription loops
│   ├── prompts/                # Version-controlled instructions and IELTS band descriptors
│   └── assets/fonts/           # Fonts embedded in generated PDF activity reports
├── tests/                      # Route, service, authentication, worker and rule tests
├── .env.example                # Production-style environment variable template
├── requirements.txt            # Runtime Python dependencies
├── requirements-dev.txt        # Development and testing Python dependencies
└── Dockerfile                  # Production Uvicorn image
```

The database schema is defined separately in [`database/migrations`](../../database/migrations). The generated [`app/models/tables.py`](../../services/api/app/models/tables.py) maps that schema; it is not the migration source of truth.

### How the components relate

A typical request follows this path:

1. [`app/main.py`](../../services/api/app/main.py) receives the request, applies CORS, and dispatches it to a router under `app/api/routes`.
2. A route asks FastAPI to validate path/query values and a Pydantic request body, acquire a request-scoped SQLAlchemy `Session`, and—where required—resolve the signed-in user and role.
3. The route calls a function in `app/services`. Services own the business rules, database queries, locking, and domain-level error conditions.
4. Services read and write the SQLAlchemy models in `app/models/tables.py`. Routes translate expected service errors into stable HTTP responses and validate returned data against a response schema.
5. Some writes enqueue work rather than completing it in the HTTP request. Submitting an exam creates grading jobs; the background grading worker later calls Gemini and stores validated results.
6. PostgreSQL audit triggers record changes to audited tables. The request's authenticated user ID is attached to the database transaction so the audit entry identifies the actor; worker changes are recorded as system activity.

This separation keeps HTTP concerns in routes, API contracts in schemas, and reusable application behavior in services. Workers reuse the same services and models instead of maintaining a separate implementation.

### Data model at a glance

The main table groups and relationships are:

| Domain | Principal tables | Relationship |
| --- | --- | --- |
| Identity and access | `users`, `user_roles`, `user_identities`, `countries` | A local user has one application role and may have an external identity. Microsoft identity linking is separate from role assignment. |
| Plans and billing terms | `subscription_plans`, `subscription_statuses`, `subscriptions`, `extra_review_purchases` | A Student has at most one active term. The plan attached to that term defines quotas, history, feedback access, billing behavior, and optional extra reviews. |
| Exams | `task_types`, `tasks`, `submissions`, `submission_drafts`, `submission_responses` | A submission starts with two mutable drafts. Finalisation copies them into two response rows and changes the submission out of the open state. |
| Grading | `grading_jobs`, `results_overall`, `results_criteria`, `results_detail`, `results_annotations` | Each response gets a job and can accumulate versioned AI or human overall results. Each result has criterion bands/comments and quote-offset annotations. |
| Teacher workflow | `review_requests` | An exam-level request is represented by one row per response/task, so assignment and completion can progress independently. |
| Audit | `audit_log` | Database triggers capture audited row changes, before/after data, time, and the request actor when one exists. |



## Endpoint conventions

- **Base path:** every application endpoint below starts with `/api/v1`.
- **Authentication:** protected endpoints expect `Authorization: Bearer <access-token>`.
- **Roles:** `Student`, `Teacher`, and `Admin` access is exact. An Admin does not implicitly inherit Teacher or Student routes.
- **Validation:** invalid Pydantic bodies, query values, and path values normally return `422`. See `<api>/docs` for the exact schema, limits, enums, defaults, and documented responses.
- **Time:** persisted and compared timestamps are UTC. Client timestamps such as autosave versions and activity filters must include a timezone.
- **Errors:** business-rule conflicts commonly use `403`, `404`, `409`, or `422`; temporary backend unavailability uses `503`. Structured `detail.code` values allow the frontend to distinguish selected cases such as quota exhaustion or an autosave conflict.
- **Ownership:** Student operations are scoped to `current.user.id` in service queries. A Student cannot retrieve or mutate another Student's submission by guessing an ID.

## Complete endpoint list

The summaries below are deliberately brief. Use **`<api>/docs`** for full details about each operation and the schemas for every request and response object.

### Platform, authentication and current user

| Method | Path | Access | Summary |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health` | Public | Liveness check. Returns `{"status":"ok"}` without checking PostgreSQL. |
| `GET` | `/api/v1/health/ready` | Public | Readiness check. Executes `SELECT 1`; returns `503` if the database cannot be reached. |
| `POST` | `/api/v1/auth/sync-profile` | Signed in | Validates the token, links or creates the local account when necessary, and returns the current local profile. |
| `POST` | `/api/v1/auth/logout` | Public | Returns `{"status":"ok"}`. It does not revoke a token or end a server session; MSAL and the frontend perform logout. |
| `GET` | `/api/v1/me` | Signed in | Returns the authenticated local user's identity, exact role, role ID, and active state. |

### Student subscriptions

Every route in this section requires the exact `Student` role.

| Method | Path | Summary |
| --- | --- | --- |
| `GET` | `/api/v1/student/me/subscriptions/current` | Returns the term that applies now, first catching up a term that ended before the renewal worker ran. |
| `GET` | `/api/v1/student/me/subscriptions/usage` | Returns the current usage window, exam and review consumption, extra reviews, history allowance, detailed-feedback entitlement, and reset dates. |
| `GET` | `/api/v1/student/me/subscriptions` | Returns visible subscription history. Historical Free terms are hidden; the current Free term and paid terms remain visible. |
| `GET` | `/api/v1/student/subscription-plans` | Lists active plans in price order, including quotas, history limits, feedback entitlement, billing interval, tier, and extra-review price. |
| `POST` | `/api/v1/student/me/subscriptions/change-plan` | Changes to a requested plan. Upgrades start immediately; downgrades and same/lower-tier switches are scheduled for term end; selecting Free requests cancellation at term end. |
| `POST` | `/api/v1/student/me/subscriptions/{subscription_id}/cancel` | Schedules a paid subscription to end with its current term. A Free subscription cannot be cancelled. |
| `POST` | `/api/v1/student/me/subscriptions/{subscription_id}/resume` | Removes a pending cancellation or scheduled plan change so the current plan renews normally. |

### Student exams and results

Every route in this section requires the exact `Student` role and enforces ownership.

| Method | Path | Summary |
| --- | --- | --- |
| `POST` | `/api/v1/student/me/submissions` | Starts an Academic or General exam (`201`). Enforces the monthly quota and one-open-exam rule, selects one active task of each required type, and creates two empty drafts with a shared deadline. |
| `GET` | `/api/v1/student/me/submissions/current` | Reloads the Student's open exam, both drafts, timing data, task instructions, and server save versions; returns `404` when no exam is open. |
| `GET` | `/api/v1/student/me/submissions/{submission_id}/drafts/{task_id}` | Returns one draft from an owned, open submission. |
| `PATCH` | `/api/v1/student/me/submissions/{submission_id}/drafts/{task_id}` | Autosaves a draft and recalculates its word count. `base_server_saved_at` provides optimistic concurrency control; stale saves and saves after the deadline return `409`. |
| `POST` | `/api/v1/student/me/submissions/{submission_id}/abandon` | Marks an open exam abandoned and returns `204`. Abandoned exams do not consume the monthly exam allowance. |
| `POST` | `/api/v1/student/me/submissions/{submission_id}/submit` | Finalises both task responses and creates one grading job per task. It accepts exactly two distinct task drafts; if the deadline has passed, the persisted drafts are used and the finalisation is recorded as timed out. |
| `GET` | `/api/v1/student/me/submissions` | Lists the Student's visible completed exam summaries and grading states. Plan history count/time limits are applied. |
| `GET` | `/api/v1/student/me/submissions/{submission_id}` | Returns an owned completed exam, responses, current results, grading state, and active review request. Plan history limits and the detailed-feedback entitlement are enforced. |

### Student teacher-review requests

Every route in this section requires the exact `Student` role and enforces submission ownership.

| Method | Path | Summary |
| --- | --- | --- |
| `POST` | `/api/v1/student/me/submissions/{submission_id}/review-request` | Requests a review of both tasks (`201`), with an optional comment per task. The exam must be submitted and no longer waiting for AI grading. It consumes a plan review, or purchases an extra when `buy_extra` is true and the plan permits it, then initially assigns both tasks to a random active Teacher. |
| `DELETE` | `/api/v1/student/me/submissions/{submission_id}/review-request` | Cancels both task requests and returns `204`. Cancellation is allowed only while neither task has been reviewed and gives the plan review allowance back. |

### Teacher endpoints

Every route in this section requires the exact `Teacher` role. Teachers can see all Students' submitted exams; Student subscription-history restrictions do not apply.

| Method | Path | Summary |
| --- | --- | --- |
| `GET` | `/api/v1/teacher/submissions` | Lists submitted exams across Students. Supports optional `student_id` plus `limit`/`offset` pagination and includes Student and review-request status summaries. |
| `GET` | `/api/v1/teacher/submissions/{submission_id}` | Returns full exam and feedback detail, Student identity, and assignment/review information. |
| `GET` | `/api/v1/teacher/teachers` | Lists active Teachers with the number of exams still pending in each queue; used when reassigning work. |
| `GET` | `/api/v1/teacher/review-requests` | Lists review requests. Supports `status=pending|completed|all`, optional `assigned_to`, and `limit`/`offset`. |
| `PATCH` | `/api/v1/teacher/review-requests/{submission_id}/assignee` | Reassigns every still-pending task in an exam's request to an active Teacher. Completed tasks retain their reviewer. |
| `POST` | `/api/v1/teacher/review-requests/{submission_id}/tasks/{task_number}/review` | Saves a human result revision for task 1 or 2 (`201`). Annotation quotes must occur in the essay, and no criterion band may be lower than the current result. Completing one task assigns the remaining pending task to the reviewing Teacher. |

### Administrator users and subscriptions

Every route in this section requires the exact `Admin` role.

| Method | Path | Summary |
| --- | --- | --- |
| `GET` | `/api/v1/admin/users` | Lists all local users with their role, active state, Microsoft identity-link status, and current subscription summary. |
| `POST` | `/api/v1/admin/users` | Pre-registers an active Teacher or Admin (`201`) by email and profile. The Microsoft identity is linked on that person's first authenticated request. Students self-register through authentication and cannot be created here. |
| `GET` | `/api/v1/admin/users/{user_id}` | Returns one user's administrative summary or `404`. |
| `GET` | `/api/v1/admin/users/{user_id}/subscriptions` | Returns the selected user's visible subscription history. |
| `PATCH` | `/api/v1/admin/users/{user_id}/active-state` | Enables or disables an account. Disabling ends its active subscription; re-enabling an eligible Student creates a Free subscription when needed. |
| `PATCH` | `/api/v1/admin/users/{user_id}/role` | Changes a non-Admin user's role. Leaving the Student role ends the subscription; becoming an active Student creates a Free subscription when needed. Existing Admin roles cannot be changed. |
| `POST` | `/api/v1/admin/users/{user_id}/subscriptions` | Creates a subscription (`201`) for an active Student who has no active subscription. |
| `POST` | `/api/v1/admin/users/{user_id}/subscriptions/{subscription_id}/cancel` | Schedules the selected Student's paid subscription to end at term end. |
| `POST` | `/api/v1/admin/users/{user_id}/subscriptions/change-plan` | Applies the same immediate-upgrade/scheduled-change rules as the Student plan-change endpoint to the selected user. |
| `POST` | `/api/v1/admin/users/{user_id}/subscriptions/{subscription_id}/resume` | Removes a pending cancellation or scheduled plan change for the selected user. |
| `GET` | `/api/v1/admin/subscription-plans` | Lists active plans and their prices, intervals, quotas, history limits, tiers, and feedback features. |

### Administrator activity and metrics

Every route in this section requires the exact `Admin` role.

| Method | Path | Summary |
| --- | --- | --- |
| `GET` | `/api/v1/admin/activity` | Returns the readable audit activity feed. Filters include audited table, actor, timezone-aware `since`/`until`, system changes, and `limit`/`offset`; system activity is excluded by default. |
| `GET` | `/api/v1/admin/activity/report.pdf` | Generates a no-cache PDF aggregate of the filtered activity. The report is rejected with `422` if more than 50,000 events match. |
| `GET` | `/api/v1/admin/metrics` | Returns dashboard overview, monthly series, and key metrics in UTC/AUD. `months` is 1–24 (default 6), `window_days` is 7–365 (default 30), and responses allow private caching for 60 seconds. Metrics unsupported by current data are named in `unavailable_metrics`. |

### Generated FastAPI endpoints

These routes are not under `/api/v1` and do not contain application data operations.

| Method | Path | Summary |
| --- | --- | --- |
| `GET` | `/docs` | Interactive Swagger UI generated from the OpenAPI document. |
| `GET` | `/openapi.json` | Machine-readable OpenAPI schema, including request/response component schemas. |

## Authentication and RBAC

Authentication and role checks live in [`app/core/auth.py`](../../services/api/app/core/auth.py). They are enforced as FastAPI dependencies before protected route handlers run.

### Token validation

In a deployed environment, `get_current_user`:

1. Requires an HTTP Bearer credential; a missing credential returns `401` with `WWW-Authenticate: Bearer`.
2. Uses the configured Microsoft Entra JWKS endpoint to obtain the signing key.
3. Decodes only an `RS256` access token and validates its signature, expiry, issuer, and API audience.
4. Requires the configured delegated scope (normally `access_as_user`) in the token's `scp` claim.
5. Uses `oid`, falling back to `sub`, as the stable Microsoft subject and requires a valid email claim.

The token proves identity and API scope; it does **not** grant an ELA Pro role. Roles and active state are always read from the local PostgreSQL user record.

### Local account synchronisation

After validation, the backend synchronises the identity:

- An existing `user_identities` match loads its local user.
- If the Microsoft subject is new but the email matches a pre-registered local user, the Microsoft identity is linked to that user. This is how an administrator provisions Teachers and other Administrators without assigning privileged roles from token claims.
- If neither identity nor email exists, a new Student is created and linked, and a Free subscription is created in the same transaction.
- If a Microsoft identity is already linked to a different subject for the matching user, linking is rejected rather than silently replacing it.
- Any inactive account is rejected with `403` before route-level role checks.

First-time self-registration therefore always produces a Student. Public callers cannot self-promote to Teacher or Admin.

### Role enforcement

`require_role(...)` compares the local user's `role_id` with exactly one required role and returns `403` on mismatch. Current IDs are part of the application/database contract:

| Role | Database ID | Main route area |
| --- | ---: | --- |
| Student | `1` | `/student/...` |
| Teacher | `2` | `/teacher/...` |
| Admin | `3` | `/admin/...` |

`require_any_role(...)` is available for endpoints that need to admit several roles. Database migrations and seed data must preserve the configured IDs expected by `UserRoleEnum`.

RBAC is supplemented by service-level authorisation and invariants:

- Student queries include the authenticated user ID and return `404` for inaccessible resources, preventing ID-based cross-account access.
- Teacher routes expose submitted exams and review queues across Students because that is the Teacher role's domain.
- Admin user and subscription operations validate the target user's eligibility and protect privileged state, such as preventing changes to an existing Admin's role.
- Subscription entitlements independently govern exam quota, review quota, history visibility, and detailed feedback; having the Student role alone does not bypass plan rules.

For local development, [`dev/local/local_api.py`](../../dev/local/local_api.py) replaces Entra token validation with seeded identity selectors. It does not replace database-backed role, active-state, ownership, or subscription checks, and this authentication bypass is never included in live deployments. See the [local environment guide](../../dev/local/README.md) for the local tokens.

## Important backend behavior

### Exam lifecycle and concurrency

An exam contains two tasks and moves through `open`, `submitted`, or `abandoned` states. Starting one takes a PostgreSQL transaction-level advisory lock per Student, preventing two simultaneous requests from opening two exams. Active tasks are selected randomly for the requested Academic or General task types, and the two task time allowances are combined into one exam deadline.

Draft autosave uses the last `server_saved_at` value as a version. The service locks the submission and drafts, rejects an update based on an old version, recomputes the word count server-side, and refuses saves at or after the deadline. Finalisation locks the same state, creates immutable response rows from the drafts, creates one pending grading job per response, and marks the submission submitted. The timeout worker performs the same finalisation using the latest saved drafts when the deadline passes.

### AI grading

Submitting an exam does not wait for Gemini. The grading worker polls for due jobs and:

1. Claims the oldest eligible job with `FOR UPDATE SKIP LOCKED`, allowing multiple API replicas to work safely without claiming the same row.
2. Builds a system prompt from version-controlled grading instructions, band descriptors, and task guidance, then builds a separate user prompt containing the task and Student writing. Keeping instructions separate reduces the risk of essay text being treated as model instructions.
3. Skips Gemini for blank or minimal/repetitive responses and assigns deterministic band 0 or 1 results. For longer under-length responses, application code applies consistent Task Achievement/Task Response penalties after the model grades the writing.
4. Requests JSON constrained to the `GeminiGrade` schema and validates it with Pydantic before saving anything.
5. Stores an overall result revision, four criterion results, and only annotations whose quoted text can be located in the submitted essay.

Temporary Gemini failures are retried with exponential delays capped at 60 minutes. Non-retryable failures become `failed`; exhausted retryable jobs become `dead`. A running job older than 10 minutes can be reclaimed after a worker interruption, and ownership is checked again before saving to prevent a stale worker from writing a duplicate result.

The current Academic Task 1 prompt does not send the task visual to Gemini, even when `image_url` exists. Guidance tells the model not to judge figures it cannot see, so this task type has a known grading limitation.

### Teacher reviews

A review request is conceptually for an exam but is stored as one row per task, allowing task-specific comments, assignments, and completion. Both rows are created and cancelled together. Requests wait until AI grading has completed or definitively failed, are initially assigned to one active Teacher, and consume the review allowance only after all other eligibility checks pass.

A human review becomes a new results revision with `grader_type="human"`. Submitted annotation quotes must be found in the response so highlight offsets can be stored. A Teacher may keep or raise existing criterion bands but cannot lower them. Once one task is reviewed, the other pending task follows that Teacher so one reviewer can finish the exam.

### Subscriptions, quotas and history

Each subscription row represents one billing term. Free/monthly terms are monthly; annual plans span a year, but usage allowances are still divided into monthly windows measured from the term start date.

- Upgrades start a replacement term immediately.
- Downgrades and lateral changes are stored in `scheduled_plan_id` and start after the current term.
- Cancellation allows a paid term to finish and then moves the Student to Free.
- Exam usage counts open and submitted exams; abandoning an exam gives the allowance back.
- Review usage counts exams with a non-cancelled review request; cancelling before work starts gives the allowance back.
- Extra review purchases are recorded only when the included allowance is exhausted, the plan has a price, and the request explicitly opts in.
- Plan rules can limit visible history by both count and age and can hide criterion-level feedback while retaining task summaries.

Per-Student locks serialise subscription changes and final review-quota consumption. If a request observes an expired term before the renewal worker has caught up, it reconciles that user first so stale entitlements are never applied.

### Background workers

[`app/main.py`](../../services/api/app/main.py) starts three asynchronous loops for every non-test API process and stops them during application shutdown:

| Worker | Polling | Responsibility |
| --- | ---: | --- |
| Grading jobs | 10 seconds when idle | Claims pending/stale jobs, grades responses, saves results, and records/retries failures. It processes queued work continuously without holding a database transaction while waiting for Gemini. |
| Submission timeouts | 30 seconds | Finds open exams and finalises those whose calculated deadline has passed. |
| Subscription renewals | 30 seconds | Creates missing Free subscriptions for eligible Students, rolls over ended terms, and cancels subscriptions held by inactive or non-Student users. |

The workers run in the API container rather than a separate queue service. This simplifies deployment, while the database locks and idempotent checks protect work when more than one API replica is running. Because work is persisted, a restarted or scaled-from-zero API catches up when it starts again.

### Auditing and activity reports

PostgreSQL triggers write before/after row data to `audit_log` for the user, subscription, plan, task, submission, review, overall-result, and extra-review-purchase domains. High-churn or large-text tables such as drafts, grading jobs, essay text, criterion details, and annotations are intentionally excluded.

After authentication, [`app/db/session.py`](../../services/api/app/db/session.py) stores the local user ID in transaction-local `app.user_id`. Audit triggers use it as the actor, and the session reapplies it after any later transaction begins. The value cannot leak through the connection pool because it is transaction-local. Worker changes have no actor and appear as system activity. The `as_system` helper also allows request-time catch-up work to be audited consistently as system work.

The activity service converts raw audit rows into stable event codes and readable messages. Admins can browse those events or build a filtered aggregate PDF.

### Administration and metrics

Admin services support account provisioning, activation, role changes, and subscription management while maintaining invariants such as "only active Students may hold subscriptions" and "active Students have at least a Free subscription." Dashboard metrics aggregate user, subscription, revenue, exam, result, dispute, and resolution data over validated UTC windows. Values that cannot be computed from the current schema are returned explicitly in `unavailable_metrics` rather than fabricated.

### Configuration, database sessions and CORS

[`app/core/settings.py`](../../services/api/app/core/settings.py) loads and caches configuration from environment variables (and `.env` locally). Required settings include the PostgreSQL URL, Entra issuer/JWKS/audience, and Gemini API key. Optional settings cover the Entra scope, allowed CORS origins, environment, Gemini model, and timeout.

SQLAlchemy uses a pooled synchronous engine with `pool_pre_ping=True`. `get_db` gives each request a short-lived session and always closes it. Routes and services commit only after a complete business operation and roll back expected failures, so multi-row actions such as exam finalisation and review creation remain atomic.

CORS allows credentials and all methods/headers only for the configured origins. The local default is `http://localhost:5173`; production must supply the deployed frontend origin.

## Development and operations

- The production image runs `uvicorn app.main:app` on port `8000` using [`services/api/Dockerfile`](../../services/api/Dockerfile).
- The complete local stack is started from the repository root with `./dev.ps1 up`; it runs PostgreSQL/pgvector, migrations, seed data, the API, and the web app. See [`dev/local/README.md`](../../dev/local/README.md).
- Apply schema changes as new ordered SQL files in [`database/migrations`](../../database/migrations). Migrations are not run by the production API process and must be applied before deploying code that depends on them.
- Run the backend test suite from `services/api` with `pytest`. Tests cover routes, RBAC, token validation, account synchronisation, services, grading, quotas, audits, reports, and workers.
- See the [Azure deployment guide](../deployment/azure-deployment-guide.md) for the current container, database, Entra, secrets, CORS, and rollout procedure.

