# Local setup

The aim of this setup guide is to get a locally-hosted version of the ELA Pro app running on your machine so that you can test it right away. You will need:

- Your own personal `GEMINI_API_KEY`
- Python 3.12 installed on your machine

The steps below will assume you're using a Unix-like command line. I used Git Bash on Windows.

## 1. Create local-only config files

Create `ela_rag_docker/.env`:

```env
DATABASE_URL=sqlite:///./ela_local.db
API_KEY=dev-key
GEMINI_API_KEY=your_gemini_api_key_here
AMPLIFY_BASE_URL=http://127.0.0.1:8080
```

In a cloud deployment, these variables will be entered into a secrets manager on that platform. Locally, we put them in an `.env` file.

- `DATABASE_URL` will point to an SQLite database running locally
- `API_KEY` is a mock key that will be shared by the local front and back ends
- `GEMINI_API_KEY` is used to send messages to Gemini and have submissions graded
- `AMPLIFY_BASE_URL` replaces the AWS Amplify host, and serves frontend templates locally

Create `ELA_UI/config.js` and insert the following:

```
window.APP_CONFIG = {
  API_KEY: 'dev-key',
  HOST_PORT: 'http://127.0.0.1:8008'
};
window.APP_CONFIG_READY = Promise.resolve();
```

AWS Amplify normally generates this config file automatically. We need to make a local version of the file to point the frontend to where the backend API is running. Again it is gitignored because it technically contains an API key.

## 2. Create and activate a Python environment / install dependencies

From the repo root:

```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -r ela_rag_docker/requirements.txt
```

## 3. Initialize local generated data

From the repo root:

```bash
python local_setup/init_local_db.py
python local_setup/seed_local_questions.py
python local_setup/seed_local_vector_store.py --max-rows 100
```

The hosted app was pointing at an already-existing database and vector store. We need to mock these locally. Therefore, the generated database `ela_rag_docker/ela_local.db` and vector store `ela_rag_docker/vector_store/` should not be version controlled.

- `init_local_db.py` creates the SQLite tables and seeds IELTS task types.
- `seed_local_questions.py` adds a small local question bank for the "Generate Question" feature.
- `seed_local_vector_store.py` builds the local FAISS vector store from `datasets/processed_dataset2_train_data.csv`.

I haven't gone deep on this yet, but it seems that FAISS vector storage is used to fetch relevant examples of previous questions/answers (super efficiently) to give Gemini some context in its decision making when it receives a submission.

## 4. Start the frontend

In a new Git Bash terminal:

```bash
cd /c/Users/jorda/Documents/INFO3013-Capstone1-GroupA-2026/ELA_UI
python -m http.server 8080
```

Why: this replaces AWS Amplify for local testing. It serves the frontend at `http://127.0.0.1:8080/index.html` and also serves result templates used by the backend.

## 5. Start the backend

In another Git Bash terminal:

```bash
cd /c/Users/jorda/Documents/INFO3013-Capstone1-GroupA-2026
source .venv/Scripts/activate
cd ela_rag_docker
uvicorn main:app --reload --host 127.0.0.1 --port 8008
```

Replaces the hosted FastAPI service.

## 6. Smoke test

From the repo root, with the backend running:

```bash
bash local_setup/smoke_test_local.sh
```

This checks:

- the backend health endpoint
- the local FAISS vector store
- the local question endpoint

If the script fails, check the backend terminal for the Python error.

## 7. Use the app

Open:

```text
http://127.0.0.1:8080/index.html
```

## Do not commit

These are local/generated files and should stay ignored:

```text
.venv/
ELA_UI/config.js
ela_rag_docker/.env
ela_rag_docker/ela_local.db
ela_rag_docker/vector_store/
__pycache__/
*.pyc
```

## Cleanup local state

If you have already got rows in your local DB and you want to expunge all state so that you can work on a clean version, do the following:

From the repo root:

- Stop the backend and frontend servers with Ctrl+C

- Ensure your venv is activated:

```bash
source .venv/Scripts/activate
```

- Delete generated local backend mock state
```bash
rm -f ela_rag_docker/ela_local.db
rm -rf ela_rag_docker/vector_store
```

- Recreate the local DB, seeded tasks and questions, and FAISS vector store
```bash
python local_setup/init_local_db.py
python local_setup/seed_local_questions.py
python local_setup/seed_local_vector_store.py --max-rows 100
```

- Repeat steps 4 - 6 from the original setup procedure to restart the client, server and run a smoketest

Note that `.env`, `.venv/` and `ELA_UI/config.js` can remain. They do not need to be reset to get a "fresh app".