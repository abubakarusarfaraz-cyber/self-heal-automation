from typing import Literal, Optional
from pydantic import BaseModel, Field


ActionType = Literal["click", "fill", "select", "press", "goto", "finish", "fail"]


class BrowserAction(BaseModel):
    action: ActionType = Field(..., description="Browser action to perform next.")
    element_id: Optional[str] = Field(
        default=None,
        description="Target element ID or selector from the distilled DOM when interacting with an element.",
    )
    value: Optional[str] = Field(
        default=None,
        description="Text to type, option to select, key name to press, or URL for goto.",
    )
    is_high_stakes: bool = Field(
        default=False,
        description="True when the action submits forms, pays, deletes records, or changes account state.",
    )
    reason: str = Field(..., description="Brief explanation for choosing this action.")
