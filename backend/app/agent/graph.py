import os
from pathlib import Path
from typing import Literal, Optional, TypedDict
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from backend.app.schemas.agent_io import BrowserAction
from worker.browser_runner import BrowserRunner

PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env", override=False)


class AgentState(TypedDict):
    goal: str
    start_url: str
    dom_snapshot: str
    screenshot_b64: Optional[str]
    proposed_action: Optional[BrowserAction]
    last_observation: str
    last_error: Optional[str]
    step_count: int
    retry_count: int
    max_steps: int
    max_retries_per_step: int
    approved_for_current_step: bool
    status: Literal["running", "waiting_approval", "completed", "failed"]


class RecoveryDecision(BaseModel):
    diagnosis: str = Field(..., description="Why the previous action failed.")
    recovery_action: BrowserAction = Field(
        ..., description="Next corrective browser action to recover or proceed."
    )


def _get_llm() -> ChatGoogleGenerativeAI:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError(
            "GOOGLE_API_KEY or GEMINI_API_KEY is not set. Add it to .env or your PowerShell environment."
        )
    return ChatGoogleGenerativeAI(
        model=model_name,
        google_api_key=api_key,
        temperature=0.1,
    )


def build_agent_graph(runner: BrowserRunner, checkpointer: BaseCheckpointSaver):
    llm = _get_llm()
    planner_llm = llm.with_structured_output(BrowserAction)
    healer_llm = llm.with_structured_output(RecoveryDecision)

    async def observe_node(state: AgentState) -> dict:
        dom_text = await runner.get_distilled_dom()
        screenshot = await runner.take_screenshot_base64()
        return {
            "dom_snapshot": dom_text,
            "screenshot_b64": screenshot,
            "approved_for_current_step": False,
            "status": "running",
        }

    async def plan_node(state: AgentState) -> dict:
        if state["step_count"] >= state["max_steps"]:
            return {
                "status": "failed",
                "last_observation": f"Reached max_steps limit ({state['max_steps']}).",
            }

        system_msg = SystemMessage(
            content=(
                "You are an autonomous web agent. Inspect the distilled DOM and goal, "
                "then output the single best next BrowserAction. "
                "Set is_high_stakes=true before clicking submit/pay/delete buttons or finalizing irreversible actions."
            )
        )
        human_msg = HumanMessage(
            content=[
                {
                    "type": "text",
                    "text": (
                        f"Goal: {state['goal']}\n"
                        f"Step: {state['step_count'] + 1}/{state['max_steps']}\n"
                        f"Last observation: {state['last_observation']}\n"
                        f"Distilled DOM:\n{state['dom_snapshot']}"
                    ),
                },
                *(
                    [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{state['screenshot_b64']}"},
                        }
                    ]
                    if state.get("screenshot_b64")
                    else []
                ),
            ]
        )

        decision: BrowserAction = await planner_llm.ainvoke([system_msg, human_msg])
        next_status = "completed" if decision.action == "finish" else (
            "failed" if decision.action == "fail" else "running"
        )
        return {
            "proposed_action": decision,
            "retry_count": 0,
            "last_error": None,
            "status": next_status,
        }

    def route_after_plan(state: AgentState) -> str:
        if state["status"] in {"completed", "failed"}:
            return END
        action = state.get("proposed_action")
        if action and action.is_high_stakes and not state.get("approved_for_current_step"):
            return "hitl_approval"
        return "execute"

    async def hitl_approval_node(state: AgentState) -> Command[Literal["execute", "__end__"]]:
        action = state.get("proposed_action")
        approval_request = {
            "reason": "High-stakes browser action requires human approval.",
            "goal": state["goal"],
            "proposed_action": action.model_dump() if action else None,
            "screenshot_b64": state.get("screenshot_b64"),
        }
        human_decision = interrupt(approval_request)

        approved = bool(human_decision and human_decision.get("approved"))
        override_value = human_decision.get("value") if isinstance(human_decision, dict) else None

        if approved and action:
            updated_action = action.model_copy(
                update={"value": override_value if override_value is not None else action.value}
            )
            return Command(
                update={
                    "proposed_action": updated_action,
                    "approved_for_current_step": True,
                    "status": "running",
                },
                goto="execute",
            )

        feedback = (
            human_decision.get("feedback", "Human rejected the high-stakes action.")
            if isinstance(human_decision, dict)
            else "Human rejected the high-stakes action."
        )
        rejection_msg = f"HITL rejected action: {feedback}"
        return Command(
            update={
                "proposed_action": None,
                "approved_for_current_step": False,
                "last_error": rejection_msg,
                "last_observation": rejection_msg,
                "status": "failed",
            },
            goto=END,
        )

    async def execute_node(state: AgentState) -> dict:
        action = state.get("proposed_action")
        if not action:
            return {"last_error": "No proposed_action to execute.", "status": "running"}

        try:
            result_msg = await runner.execute_action(
                action=action.action,
                element_id=action.element_id,
                value=action.value,
            )
            return {
                "step_count": state["step_count"] + 1,
                "last_observation": result_msg,
                "last_error": None,
                "proposed_action": None,
                "status": "running",
            }
        except Exception as exc:
            return {
                "retry_count": state["retry_count"] + 1,
                "last_error": str(exc),
                "status": "running",
            }

    def route_after_execute(state: AgentState) -> str:
        if state.get("last_error"):
            if state["retry_count"] <= state["max_retries_per_step"]:
                return "heal"
            return END
        return "observe"

    async def heal_node(state: AgentState) -> dict:
        fresh_dom = await runner.get_distilled_dom()
        fresh_screenshot = await runner.take_screenshot_base64()
        failed_action = state.get("proposed_action")

        system_msg = SystemMessage(
            content=(
                "A browser action failed. Diagnose why it failed (e.g., modal/overlay, stale ID, "
                "wrong frame, or dynamic element) and choose a corrective recovery_action from the fresh DOM."
            )
        )
        human_msg = HumanMessage(
            content=[
                {
                    "type": "text",
                    "text": (
                        f"Goal: {state['goal']}\n"
                        f"Failed action: {failed_action.model_dump() if failed_action else None}\n"
                        f"Error: {state['last_error']}\n"
                        f"Attempt {state['retry_count']}/{state['max_retries_per_step']}\n"
                        f"Fresh DOM:\n{fresh_dom}"
                    ),
                },
                *(
                    [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{fresh_screenshot}"},
                        }
                    ]
                    if fresh_screenshot
                    else []
                ),
            ]
        )

        recovery: RecoveryDecision = await healer_llm.ainvoke([system_msg, human_msg])
        return {
            "dom_snapshot": fresh_dom,
            "screenshot_b64": fresh_screenshot,
            "proposed_action": recovery.recovery_action,
            "last_observation": f"Self-healing ({recovery.diagnosis})",
            "last_error": None,
        }

    workflow = StateGraph(AgentState)
    workflow.add_node("observe", observe_node)
    workflow.add_node("plan", plan_node)
    workflow.add_node("hitl_approval", hitl_approval_node)
    workflow.add_node("execute", execute_node)
    workflow.add_node("heal", heal_node)

    workflow.add_edge(START, "observe")
    workflow.add_edge("observe", "plan")
    workflow.add_conditional_edges(
        "plan",
        route_after_plan,
        {
            "hitl_approval": "hitl_approval",
            "execute": "execute",
            END: END,
        },
    )
    workflow.add_conditional_edges(
        "execute",
        route_after_execute,
        {
            "observe": "observe",
            "heal": "heal",
            END: END,
        },
    )
    workflow.add_edge("heal", "execute")

    return workflow.compile(checkpointer=checkpointer)

