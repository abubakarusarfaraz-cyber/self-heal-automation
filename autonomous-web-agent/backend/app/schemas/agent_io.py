from typing import Literal, Optional
from pydantic import BaseModel, Field


ActionType = Literal[
    "click",
    "type_text",
    "select_option",
    "scroll",
    "wait",
    "finish",
    "fail",
]


class BrowserAction(BaseModel):
    thought: str = Field(..., description="Concise reasoning based on the distilled DOM and goal.")
    action: ActionType
    element_id: Optional[int] = Field(
        default=None, description="Numeric ID from the distilled DOM for element actions."
    )
    value: Optional[str] = Field(
        default=None, description="Text to type, option value to select, or scroll direction."
    )
    is_high_stakes: bool = Field(
        default=False,
        description="True when submitting forms, paying, deleting, or making irreversible changes.",
    )