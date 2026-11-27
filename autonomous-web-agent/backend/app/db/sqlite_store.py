import os
import sqlite3
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

DB_PATH = os.getenv("DATABASE_URL", "sqlite:///./agent_state.db").replace("sqlite:///", "")
CHECKPOINT_PATH = os.getenv("CHECKPOINT_DB_PATH", "./checkpoints.sqlite")


def init_task_db(db_path: str = DB_PATH) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                thread_id TEXT PRIMARY KEY,
                goal TEXT NOT NULL,
                start_url TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'running',
                step_count INTEGER NOT NULL DEFAULT 0,
                pending_approval_payload TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def get_checkpointer() -> AsyncSqliteSaver:
    return AsyncSqliteSaver.from_conn_string(CHECKPOINT_PATH)