# ELA Pro Local Postman Collection

This directory contains a Postman collection for exercising the ELA Pro
FastAPI backend through the repository's local Docker environment. No access
to the original Postman workspace or Microsoft Entra tenant is required.

See `dev/local/README.md` for local environment setup instructions.

## Files

- `ELA-Pro-Local.postman_collection.json` — requests, tests, authorization
  configuration, descriptions, and saved response examples.
- `ELA-Pro-Local.postman_environment.json` — localhost base URL, local
  development tokens, and empty workflow variables.
- `ELA-Pro-Local-response-examples.pdf` — optional static summary of saved
  examples.

## Prerequisites

- Docker Desktop configured to use Linux containers
- Docker Compose v2
- Postman Desktop
- A root `.env.local` file based on `dev/local/env.example`

The Postman smoke and RBAC tests do not require Microsoft Entra ID. A nonempty
placeholder may be used for `GEMINI_API_KEY` provided nonblank submissions are
not sent for grading.