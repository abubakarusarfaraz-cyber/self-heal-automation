# Self-Healing HITL Web Agent

An autonomous web automation agent with **Human-in-the-Loop (HITL)** checkpoints, built with **FastAPI**, **LangGraph**, **Playwright**, and **SQLite**.

## Architecture

- **API & Orchestration (`backend/` & `autonomous-web-agent/backend/`):** FastAPI service exposing endpoints to start runs, inspect graph/checkpoint state, and resume HITL steps backed by SQLite (`agent_runs.db` / `agent_state.db` and `checkpoints.sqlite`).
- **Browser Worker (`worker/` & `autonomous-web-agent/worker/`):** Playwright-driven execution layer with DOM distillation (`dom_distiller.js`) and configurable per-step retries (`MAX_RETRIES_PER_STEP`) and step caps (`MAX_STEPS`).
- **Verification & Tooling:** PowerShell test runner (`run_herokuapp_suite.ps1`) and diagnostic scripts (`env_check.py`, `debug_run.py`).

## Environment Setup

1. Create and activate `.venv`: `python -m venv .venv` then `.\.venv\Scripts\Activate.ps1`
2. Copy template: `Copy-Item .\.env.example .\.env` and add your API key
3. Check environment: `python .\env_check.py`

## Running the Backend (`uvicorn`)

- Root backend: `uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000`
- Nested backend: `uvicorn autonomous-web-agent.backend.app.main:app --reload --host 127.0.0.1 --port 8000`
- OpenAPI docs: `[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)`

## API & HITL Workflow

1. **Start Run:** Submit a task payload to initialize a LangGraph thread and persist run metadata in SQLite.
2. **Execute & Self-Heal:** Playwright extracts DOM context (`dom_distiller.js`), runs actions, and retries failed steps up to `MAX_RETRIES_PER_STEP` within `MAX_STEPS`.
3. **HITL Pause & Resume:** On a human-in-the-loop checkpoint, inspect thread state in SQLite and send a resume/approval request with the thread ID.

## Verification Suite

- Run suite: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` then `.\run_herokuapp_suite.ps1`
- Quick debug: `python .\debug_run.py`

## Security & Persistence

- Secrets (`.env`), SQLite databases (`*.db`, `*sqlite*`), and local virtual environments (`.venv/`) are excluded via `.gitignore`.
