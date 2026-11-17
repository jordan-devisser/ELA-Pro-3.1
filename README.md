# ELA Pro

ELA Pro is an AI-powered IELTS writing assessment platform. Students can complete timed Academic or General writing exams, receive Gemini-generated band scores and feedback, and request teacher reviews. Teachers can review submissions and monitor student performance, while administrators manage users, subscriptions, activity reports, and platform metrics.

The application is split into a React single-page app, a FastAPI service with in-process background workers, authentication via Microsoft Entra External ID, and PostgreSQL with pgvector. It is intended to be deployed to an Azure cloud environment, although setup instructions for a local mock environment are included.

## Core capabilities

- Timed IELTS writing exams (General and Academic) with two Tasks and autosaving drafts.
- Asynchronous AI grading with version-controlled prompts and band descriptors.
- Teacher review requests, assignment, annotations, and revisions.
- Subscription plans, usage limits, and subscription lifecycle management.
- Student, Teacher, and Administrator role-based access control.
- Administrative metrics, audit history, and PDF reports.

For the deployed-system view, see the [architecture diagram](docs/architecture/system-architecture.png) and [ERD](docs/architecture/database-erd.png). For a detailed backend and data-flow description, see the [API guide](docs/api/README.md).

## Repository structure

```text
.
|-- apps/
|   `-- web/                 # React + TypeScript + Vite frontend
|-- services/
|   `-- api/                 # FastAPI application, workers, prompts, and tests
|-- database/
|   |-- migrations/          # Ordered PostgreSQL schema migrations
|   |-- scripts/             # Model generation and development seed tooling
|   `-- seed/dev/            # Local-only CSV seed data
|-- dev/local/               # Docker-based local auth, migration, and seed harness
|-- docs/
|   |-- api/                 # API reference and Postman collection
|   |-- architecture/        # Deployed-system architecture diagram + entity relationship diagram
|   `-- deployment/          # Azure deployment and operations guide
|-- .github/workflows/       # Backend CI/image build and frontend deployment
|-- compose.local.yml        # Complete local stack definition
`-- dev.ps1                  # PowerShell wrapper for local stack commands
```

## Quick start

### Prerequisites

- Docker Desktop for Windows, running Linux containers with Docker Compose v2.
- A private Google Gemini API key.
- PowerShell.

Node.js, Python, PostgreSQL, and pgvector run inside containers and are not required on the host.

### 1. Configure the local environment

From the repository root:

```powershell
Copy-Item dev/local/env.example .env.local
notepad .env.local
```

Replace the placeholder `GEMINI_API_KEY`. Give `COMPOSE_PROJECT_NAME` a short, unique lowercase value. The `.env.local` file is ignored by Git and must not be committed.

### 2. Start the stack

```powershell
.\dev.ps1 up
```

The first start builds the images, starts PostgreSQL, applies migrations, loads development data when the database is empty, and launches the API and frontend. Later starts reuse the persistent database volume.

### 3. Open the application

| Role | Local URL | Seeded user |
| --- | --- | --- |
| Student | <http://localhost:5173/?as=student> | `student01@example.com` |
| Teacher | <http://localhost:5173/?as=teacher> | `teacher01@example.com` |
| Administrator | <http://localhost:5173/?as=admin> | `admin@example.com` |

The API documentation is available at <http://localhost:8000/docs>. Local Swagger/Postman requests can use `local-student`, `local-teacher`, or `local-admin` as bearer tokens.

Common commands:

| Command | Purpose |
| --- | --- |
| `.\dev.ps1 status` | Show service state and health. |
| `.\dev.ps1 logs` | Follow frontend and API logs. |
| `.\dev.ps1 down` | Stop containers and preserve local database data. |
| `.\dev.ps1 reset -Force` | Delete the local database volume and rebuild it from migrations and seed data. |

See the [complete local development guide](dev/local/README.md) for database access, hot reload, Gemini grading, migrations, troubleshooting, and safety notes.

## Testing and checks

Run tests from `services/api` after installing its development requirements:

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt
pytest -q
```

## Documentation index

### Project and operations

| Document | Contents |
| --- | --- |
| [Backend API guide](docs/api/README.md) | API structure, endpoints, authentication, data model, workers, and domain behaviour. |
| [Frontend SPA guide](apps/web/README.md) | Routes, React components, styling, authentication flow, and local setup notes. |
| [Azure deployment guide](docs/deployment/azure-deployment-guide.md) | Azure resources, Entra configuration, secrets, database provisioning, CI/CD, and rollout. |
| [Local environment setup guide](dev/local/README.md) | Full Docker setup, local identities, common workflows, data reset, and troubleshooting. |
| [Local Postman guide](docs/api/postman/README.md) | Importing and using the checked-in local API collection and environment. |
| [System architecture diagram](docs/architecture/system-architecture.png) | Browser, identity, CI/CD, Azure, API, worker, database, and Gemini relationships. |
| [Entity relationship diagram](docs/architecture/database-erd.png) | Tables, columns, cardinality and relationships, categories. |

### Third-party notices

- [Noto Sans Open Font License](services/api/app/assets/fonts/OFL.txt)
