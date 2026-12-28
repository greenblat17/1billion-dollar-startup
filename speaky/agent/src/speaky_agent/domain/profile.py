from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    level: str | None
    goal: str | None
