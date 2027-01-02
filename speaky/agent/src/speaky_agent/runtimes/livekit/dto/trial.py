from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, NonNegativeInt

from speaky_agent.dto.trial import TimeSelection

from . import Structured


class TrialArguments(Structured):
    starts_at: AwareDatetime
    timezone: str


class TimeChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    clock: str
    period: Literal["am", "pm", "24h", "ambiguous"]
    day: str | None = None
    day_turns_ago: NonNegativeInt = 0
    timezone: str | None = None

    def to_input(self) -> TimeSelection:
        return TimeSelection(
            self.clock, self.period, self.day, self.day_turns_ago, self.timezone
        )
