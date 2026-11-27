import json
import os
import sqlite3
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from langgraph.types import Command
from pydantic import BaseModel, Field

from backend.app.agent.graph import AgentState, build_agent_graph
from backend.app.db.sqlite_store import DB_PATH, get_checkpointer, init_task_db
from worker.browser_runner import BrowserRunner

# Load .env from project root regardless of current working directory
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


class StartRunRequest(BaseModel):
    goal: str = Field(..., min_length=3, description="Objective for the web agent.")
    start_url: str = Field(..., min_length=4, description="Target URL to open.")
    max_steps: int = Field(default_factory=lambda: int(os.getenv("MAX_STEPS", "15")), ge=1, le=50)
    max_retries_per_step: int = Field(
        default_factory=lambda: int(os.getenv("MAX_RETRIES_PER_STEP", "3")), ge=0, le=10
    )


class ResumeRunRequest(BaseModel):
    approved: bool = Field(..., description="True to approve the high-stakes action, False to reject.")
    value: Optional[str] = Field(default=None, description="Optional override value for the action.")
    feedback: Optional[str] = Field(default=None, description="Optional reason if rejecting.")


class SessionRuntime:
    def __init__(self, thread_id: str, runner: BrowserRunner, graph: Any) -> None:
        self.thread_id = thread_id
        self.runner = runner
        self.graph = graph


active_sessions: dict[str, SessionRuntime] = {}
_checkpointer_cm: Any = None
_checkpointer: Any = None


def _upsert_run_record(
    thread_id: str,
    goal: str,
    start_url: str,
    status: str,
    step_count: int,
    pending_payload: Optional[dict[str, Any]] = None,
) -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            INSERT INTO agent_runs (thread_id, goal, start_url, status, step_count, pending_approval_payload, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(thread_id) DO UPDATE SET
                status = excluded.status,
                step_count = excluded.step_count,
                pending_approval_payload = excluded.pending_approval_payload,
                updated_at = CURRENT_TIMESTAMP;
            """,
            (
                thread_id,
                goal,
                start_url,
                status,
                step_count,
                json.dumps(pending_payload) if pending_payload is not None else None,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _update_run_status(
    thread_id: str,
    status: str,
    step_count: Optional[int] = None,
    pending_payload: Optional[dict[str, Any]] = None,
) -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        if step_count is not None:
            conn.execute(
                """
                UPDATE agent_runs
                SET status = ?, step_count = ?, pending_approval_payload = ?, updated_at = CURRENT_TIMESTAMP
                WHERE thread_id = ?;
                """,
                (
                    status,
                    step_count,
                    json.dumps(pending_payload) if pending_payload is not None else None,
                    thread_id,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE agent_runs
                SET status = ?, pending_approval_payload = ?, updated_at = CURRENT_TIMESTAMP
                WHERE thread_id = ?;
                """,
                (
                    status,
                    json.dumps(pending_payload) if pending_payload is not None else None,
                    thread_id,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _extract_interrupt_payload(graph: Any, config: dict[str, Any]) -> Optional[dict[str, Any]]:
    snapshot = graph.get_state(config)
    if not snapshot or not getattr(snapshot, "tasks", None):
        return None
    for task in snapshot.tasks:
        interrupts = getattr(task, "interrupts", None)
        if interrupts:
            first = interrupts[0]
            value = getattr(first, "value", first)
            return value if isinstance(value, dict) else {"detail": value}
    return None


async def _advance_graph(session: SessionRuntime, payload: Any, goal: str, start_url: str) -> dict[str, Any]:
    config = {"configurable": {"thread_id": session.thread_id}}
    await session.graph.ainvoke(payload, config=config)

    snapshot = session.graph.get_state(config)
    values: dict[str, Any] = snapshot.values if snapshot and snapshot.values else {}
    step_count = int(values.get("step_count", 0))
    interrupt_payload = _extract_interrupt_payload(session.graph, config)

    if interrupt_payload is not None:
        _update_run_status(
            session.thread_id,
            status="waiting_approval",
            step_count=step_count,
            pending_payload=interrupt_payload,
        )
        return {
            "thread_id": session.thread_id,
            "status": "waiting_approval",
            "step_count": step_count,
            "approval_request": interrupt_payload,
        }

    final_status = values.get("status") or "completed"
    if final_status == "running":
        final_status = "completed"

    _update_run_status(
        session.thread_id,
        status=final_status,
        step_count=step_count,
        pending_payload=None,
    )

    # Clean up browser session once the run reaches a terminal state
    await session.runner.stop()
    active_sessions.pop(session.thread_id, None)

    return {
        "thread_id": session.thread_id,
        "goal": goal,
        "start_url": start_url,
        "status": final_status,
        "step_count": step_count,
        "last_observation": values.get("last_observation", ""),
        "last_error": values.get("last_error"),
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _checkpointer_cm, _checkpointer
    init_task_db(DB_PATH)
    _checkpointer_cm = get_checkpointer()
    _checkpointer = await _checkpointer_cm.__aenter__()
    try:
        yield
    finally:
        for session in list(active_sessions.values()):
            await session.runner.stop()
        active_sessions.clear()
        if _checkpointer_cm is not None:
            await _checkpointer_cm.__aexit__(None, None, None)


app = FastAPI(title="Self-Healing Web Agent API", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/runs/start")
async def start_run(req: StartRunRequest) -> dict[str, Any]:
    if _checkpointer is None:
        raise HTTPException(status_code=500, detail="Checkpointer not initialized.")

    thread_id = str(uuid.uuid4())
    headless = os.getenv("HEADLESS_BROWSER", "false").lower() == "true"
    runner = BrowserRunner(headless=headless)
    graph = build_agent_graph(runner=runner, checkpointer=_checkpointer)
    session = SessionRuntime(thread_id=thread_id, runner=runner, graph=graph)
    active_sessions[thread_id] = session

    _upsert_run_record(
        thread_id=thread_id,
        goal=req.goal,
        start_url=req.start_url,
        status="running",
        step_count=0,
    )

    initial_state: AgentState = {
        "goal": req.goal,
        "start_url": req.start_url,
        "dom_snapshot": "",
        "screenshot_b64": None,
        "proposed_action": None,
        "last_observation": "Browser started; ready to observe page.",
        "last_error": None,
        "step_count": 0,
        "retry_count": 0,
        "max_steps": req.max_steps,
        "max_retries_per_step": req.max_retries_per_step,
        "approved_for_current_step": False,
        "status": "running",
    }

    try:
        await runner.start(req.start_url)
        return await _advance_graph(session, initial_state, req.goal, req.start_url)
    except Exception as exc:
        _update_run_status(thread_id, status="failed")
        await runner.stop()
        active_sessions.pop(thread_id, None)
        raise HTTPException(status_code=500, detail=f"Run failed: {exc}") from exc


@app.post("/runs/{thread_id}/resume")
async def resume_run(thread_id: str, req: ResumeRunRequest) -> dict[str, Any]:
    session = active_sessions.get(thread_id)
    if not session:
        raise HTTPException(
            status_code=404,
            detail="No active browser session found for this thread_id (it may have completed or expired).",
        )

    conn = sqlite3.connect(DB_PATH)
    try:
        row = conn.execute(
            "SELECT goal, start_url FROM agent_runs WHERE thread_id = ?;",
            (thread_id,),
        ).fetchone()
    finally:
        conn.close()

    goal = row[0] if row else ""
    start_url = row[1] if row else ""

    resume_payload = {
        "approved": req.approved,
        "value": req.value,
        "feedback": req.feedback,
    }

    try:
        return await _advance_graph(
            session=session,
            payload=Command(resume=resume_payload),
            goal=goal,
            start_url=start_url,
        )
    except Exception as exc:
        _update_run_status(thread_id, status="failed")
        await session.runner.stop()
        active_sessions.pop(thread_id, None)
        raise HTTPException(status_code=500, detail=f"Resume failed: {exc}") from exc


@app.get("/runs/{thread_id}")
async def get_run_status(thread_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(DB_PATH)
    try:
        row = conn.execute(
            """
            SELECT thread_id, goal, start_url, status, step_count, pending_approval_payload, created_at, updated_at
            FROM agent_runs WHERE thread_id = ?;
            """,
            (thread_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Run not found.")

    return {
        "thread_id": row[0],
        "goal": row[1],
        "start_url": row[2],
        "status": row[3],
        "step_count": row[4],
        "pending_approval_payload": json.loads(row[5]) if row[5] else None,
        "created_at": row[6],
        "updated_at": row[7],
    }