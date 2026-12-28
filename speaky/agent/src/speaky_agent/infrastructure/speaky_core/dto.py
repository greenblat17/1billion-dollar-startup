from typing import Literal

from pydantic import BaseModel, ConfigDict


class CoreDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_min_length=1)


class Goal(CoreDTO):
    goal_id: str
    category_id: str
    original_text: str


class Context(CoreDTO):
    student_id: str
    current_cefr: Literal["A1", "A2", "B1", "B2", "C1"] | None
    goal: Goal | None
