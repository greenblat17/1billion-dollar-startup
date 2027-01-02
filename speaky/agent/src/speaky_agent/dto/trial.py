from dataclasses import dataclass
from typing import Literal

from speaky_agent.domain.trial import Rejection

from .tools import tool_output


@dataclass(frozen=True)
class TrialResult:
    code: Rejection | Literal["CONFIRMED", "UNKNOWN", "IN_PROGRESS"]
    message: str
    confirmed_time: str | None = None

    @property
    def output(self) -> str:
        return tool_output(self.code, message=self.message)


@dataclass(frozen=True)
class TimeSelection:
    clock: str
    period: Literal["am", "pm", "24h", "ambiguous"]
    day: str | None
    day_turns_ago: int
    timezone: str | None
