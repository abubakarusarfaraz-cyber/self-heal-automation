import asyncio
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from backend.app.agent.graph import AgentState, build_agent_graph
from backend.app.db.sqlite_store import DB_PATH, get_checkpointer, init_task_db
from worker.browser_runner import BrowserRunner


async def main():
    init_task_db(DB_PATH)
    cm = get_checkpointer()
    checkpointer = await cm.__aenter__()
    runner = BrowserRunner(headless=True)
    try:
        await runner.start("https://the-internet.herokuapp.com/login")
        graph = build_agent_graph(runner=runner, checkpointer=checkpointer)
        state: AgentState = {
            "goal": "Log in using username tomsmith and password SuperSecretPassword!",
            "start_url": "https://the-internet.herokuapp.com/login",
            "dom_snapshot": "",
            "screenshot_b64": None,
            "proposed_action": None,
            "last_observation": "Browser started",
            "last_error": None,
            "step_count": 0,
            "retry_count": 0,
            "max_steps": 4,
            "max_retries_per_step": 1,
            "approved_for_current_step": False,
            "status": "running",
        }
        result = await graph.ainvoke(state, config={"configurable": {"thread_id": "debug-1"}})
        print("RESULT:", result)
    finally:
        await runner.stop()
        await cm.__aexit__(None, None, None)


if __name__ == "__main__":
    asyncio.run(main())
