import os
import sqlite3
from pathlib import Path
from typing import Any
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DB_PATH = str(PROJECT_ROOT / os.getenv("AGENT_DB_PATH", "agent_runs.db"))
CHECKPOINT_DB_PATH = str(PROJECT_ROOT / os.getenv("CHECKPOINT_DB_PATH", "checkpoints.sqlite"))


def init_task_db(db_path: str = DB_PATH) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                thread_id TEXT PRIMARY KEY,
                goal TEXT NOT NULL,
                start_url TEXT NOT NULL,
                status TEXT NOT NULL,
                step_count INTEGER NOT NULL DEFAULT 0,
                pending_approval_payload TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def get_checkpointer(checkpoint_path: str = CHECKPOINT_DB_PATH) -> Any:
    return AsyncSqliteSaver.from_conn_string(checkpoint_path)
