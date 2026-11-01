## What this environment does

- Runs every application component on the developer's machine.
- Stores data in a Docker volume that is private to that developer's Compose project.
- Uses the repository's real database schema, API routes, services, and role checks.
- Replaces Microsoft Entra/MSAL authentication with three local development identities.
- Reads each developer's private Gemini API key from an ignored `.env.local` file.
- Hot-reloads changes under `apps/web/src` and `services/api/app`.

Only authentication is mocked. Backend authorization is not mocked: the API loads the selected user from PostgreSQL and evaluates the existing `require_role(...)`, active-user, ownership, and service-layer checks. This environment intentionally does **not** test Microsoft login, OIDC redirects, Entra token validation, account registration, or identity linking.

## Prerequisites

Install the following before starting:

1. Docker Desktop for Windows, configured to use Linux containers.
2. Docker Compose v2, which is included with current Docker Desktop releases.
3. A private Gemini API key belonging to the developer.

Node.js, Python, PostgreSQL, and pgvector do not need to be installed on the host machine.

Verify Docker Desktop is running:

```powershell
docker --version
docker compose version
docker info
```

Run all commands below from the repository root—the directory containing `compose.local.yml` and `dev.ps1`.

## First-time setup

### 1. Create the private environment file

Copy the committed example to `.env.local` at the repository root:

```powershell
Copy-Item dev/local/env.example .env.local
notepad .env.local
```

Set the following values:

```dotenv
COMPOSE_PROJECT_NAME=elapro-yourname
GEMINI_API_KEY=your-private-gemini-api-key
GEMINI_MODEL=gemini-3.5-flash-lite
```

Use a short, unique, lowercase `COMPOSE_PROJECT_NAME`, especially if you use multiple clones or worktrees on the same computer. Compose uses this name to isolate containers, networks, images, and the PostgreSQL volume.

The root `.gitignore` excludes `.env.local`. Never force-add or commit it.

### 2. Start the environment

```powershell
.\dev.ps1 up
```

The first run can take several minutes because Docker must download base images and install the frontend and backend dependencies. The command then:

1. Starts PostgreSQL with pgvector.
2. Applies any database migrations that have not run before.
3. Loads the development CSV data if the database is empty.
4. Starts the FastAPI application and background workers.
5. Starts the Vite React development server.
6. Prints the frontend and API URLs.

Later runs reuse Docker build layers and the existing database volume.

## Open the React frontend

Open a role-specific URL in a browser:

| Role | URL | Seeded database user |
| --- | --- | --- |
| Student | <http://localhost:5173/?as=student> | `student01@example.com` |
| Teacher | <http://localhost:5173/?as=teacher> | `teacher01@example.com` |
| Administrator | <http://localhost:5173/?as=admin> | `admin@example.com` |

Alternatively, open <http://localhost:5173>, click **Login / Signup with Microsoft**, and enter `student`, `teacher`, or `admin` in the browser prompt.

The selected identity is stored in that tab's session storage. Use the application's Logout button or open another role-specific URL to switch accounts.

## API documentation and RBAC checks

Open the interactive API documentation:

<http://localhost:8000/docs>

Select **Authorize** and enter one of these local bearer tokens:

```text
local-student
local-teacher
local-admin
```

These are deliberately predictable local identity selectors, not secure credentials. They are accepted only by the local API launcher.

Example checks from PowerShell:

```powershell
# Expected: 200 and the seeded Student account
curl.exe -i `
  -H "Authorization: Bearer local-student" `
  http://localhost:8000/api/v1/me

# Expected: 200
curl.exe -i `
  -H "Authorization: Bearer local-student" `
  http://localhost:8000/api/v1/student/me/submissions

# Expected: 403 because a Student is not an Administrator
curl.exe -i `
  -H "Authorization: Bearer local-student" `
  http://localhost:8000/api/v1/admin/users

# Expected: 200
curl.exe -i `
  -H "Authorization: Bearer local-admin" `
  http://localhost:8000/api/v1/admin/users

# Expected: 200
curl.exe -i `
  -H "Authorization: Bearer local-teacher" `
  http://localhost:8000/api/v1/teacher/submissions
```

The local token chooses a user, but it does not supply that user's role. The API reads `role_id` and `is_active` from PostgreSQL on every request. Role changes and account disabling therefore continue to exercise the real backend authorization behavior.

## Common daily commands

Run these from the repository root:

| Command | Purpose |
| --- | --- |
| `.\dev.ps1 up` | Build anything that changed and start the complete environment in the background. |
| `.\dev.ps1 status` | Show container state and health. |
| `.\dev.ps1 logs` | Follow the API and frontend logs. Press `Ctrl+C` to stop following logs; the containers keep running. |
| `.\dev.ps1 down` | Stop and remove containers while preserving the PostgreSQL volume. |
| `.\dev.ps1 reset -Force` | Permanently delete this Compose project's database volume and rebuild from migrations and seed data. |

Use `down` for normal shutdown. Use `reset -Force` only when the local data can be discarded.

## Database access

PostgreSQL is intentionally not published on a Windows host port. The application containers reach it over the private Compose network at `db:5432`.

Open `psql` inside the database container:

```powershell
docker compose `
  --env-file .env.local `
  -f compose.local.yml `
  exec db `
  psql -U elapro -d elapro
```

Useful queries include:

```sql
SELECT id, email, role_id, is_active
FROM users
WHERE email IN (
  'student01@example.com',
  'teacher01@example.com',
  'admin@example.com'
);

SELECT id, name
FROM user_roles
ORDER BY id;

SELECT name, applied_at
FROM local_schema_migrations
ORDER BY name;
```

Exit `psql` with:

```text
\q
```

## Migrations and seed data

The `migrate` service records applied migration filenames and SHA-256 checksums in `local_schema_migrations`.

- Add schema changes as a new numbered SQL migration under `database/migrations`.
- Do not edit a migration after it has been applied to a shared or persistent environment.
- If an already-applied migration is changed locally, startup fails rather than silently applying an inconsistent schema.
- For disposable local data, `.\dev.ps1 reset -Force` recreates the database from scratch.

Development CSVs are loaded only when the `users` table is empty. Normal restarts do not overwrite local changes.

Historical seed rows that were left in `pending` or `running` grading states are marked dead during initial setup. This prevents the first startup from unexpectedly consuming Gemini quota. New grading jobs created through the application are processed normally.

## Gemini grading

The API background worker uses `GEMINI_API_KEY` only when it processes a new non-empty grading job. The key is supplied to the API container at runtime; it is not copied into the Docker image or sent to the React frontend.

To observe grading:

1. Sign in as the Student.
2. Start and submit an exam containing non-empty responses.
3. Follow the API logs:

```powershell
.\dev.ps1 logs
```

The worker checks for pending jobs periodically, so the result may not appear immediately. Invalid keys, unavailable models, rate limits, and malformed Gemini responses are recorded in the grading job and API logs.

## Hot reload and rebuilding

- Changes under `apps/web/src`, `apps/web/public`, and `apps/web/index.html` are visible to Vite through bind mounts.
- Changes under `services/api/app` cause Uvicorn to reload the local API process.
- Changes to `apps/web/package.json`, `apps/web/package-lock.json`, backend requirement files, or a Dockerfile require an image rebuild. Running `.\dev.ps1 up` includes `--build` and performs that rebuild.

## Local-only safety rules

- Never commit `.env.local` or a real Gemini key.
- Never expose the predictable local bearer tokens on a shared server.
- Never deploy `compose.local.yml` or start `local_api:app` outside a developer machine.
- Keep the mock MSAL modules and `local_api.py` under `dev/local`, outside the production frontend and backend build contexts.
- Keep local service ports bound to `127.0.0.1`.
- Use the normal production workflows and production Entra configuration for deployed environments.

The production frontend build uses `apps/web/vite.config.ts`; the mock MSAL aliases are selected only by the local Vite command. The production API image starts `app.main:app`; the authentication override is mounted and started only by `compose.local.yml`.

## Local harness files

| File | Purpose |
| --- | --- |
| `compose.local.yml` | Defines the local database, migration, seed, API, and frontend services. |
| `dev.ps1` | Windows command wrapper for starting, stopping, inspecting, and resetting the environment. |
| `.dockerignore` | Keeps secrets and unrelated files out of the local frontend build context. |
| `dev/local/env.example` | Safe template for the ignored root `.env.local`. |
| `dev/local/web.Dockerfile` | Builds the local React development image. |
| `dev/local/vite.config.ts` | Replaces MSAL imports only in the local Vite server. |
| `dev/local/msal-browser.ts` | Implements the local Student, Teacher, and Administrator identities. |
| `dev/local/msal-react.tsx` | Supplies the local MSAL-compatible React context. |
| `dev/local/local_api.py` | Overrides the FastAPI authentication dependency for local requests. |
| `dev/local/migrate.py` | Applies SQL migrations once and verifies their checksums. |
| `dev/local/seed_if_empty.py` | Loads development data once and neutralizes unfinished historical grading jobs. |

