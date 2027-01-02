from dataclasses import dataclass
from typing import Literal

from speaky_agent.domain.onboarding import Category, Stage
from speaky_agent.domain.profile import (
    Observation,
    ProfileTopic,
    QuestionOutcomes,
    QuestionUpdates,
    SelfAssessment,
    TrialAction,
)

from .trial import TimeSelection


@dataclass(frozen=True)
class AppliedFacts:
    stage: Stage
    output: str


@dataclass(frozen=True)
class OnboardingInput:
    category: Category | None
    level: SelfAssessment | Literal["retract"] | None
    experience: str | None
    preferred_address: str | None
    desired_result: str | None
    deadline: str | None
    availability: str | None
    skills: list[Observation]
    remove_skills: list[int]
    unknown: list[ProfileTopic]
    declined: list[ProfileTopic]
    answered: set[ProfileTopic]
    trial: TrialAction | None
    schedule: TimeSelection | None
    confirm_time: bool
    start_now: bool

    def question_updates(self, current: QuestionOutcomes) -> QuestionUpdates:
        updates: QuestionUpdates = {topic: "unknown" for topic in self.unknown}
        for topic in self.declined:
            updates[topic] = "declined"
        for topic in self.answered.intersection(current):
            updates[topic] = None
        return updates
