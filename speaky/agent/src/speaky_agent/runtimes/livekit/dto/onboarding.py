from typing import Literal, Self

from pydantic import NonNegativeInt, model_validator

from speaky_agent.domain.onboarding import Category
from speaky_agent.domain.profile import (
    Assessment,
    Observation,
    ProfileTopic,
    SelfAssessment,
    Skill,
    TrialAction,
)
from speaky_agent.dto.onboarding import OnboardingInput

from . import Structured
from .trial import TimeChoice


class ReportedSkill(Structured):
    skill: Skill
    assessment: Assessment
    description: str


class Facts(Structured):
    category: Category | None = None
    level: SelfAssessment | Literal["retract"] | None = None
    experience: str | None = None
    preferred_address: str | None = None
    desired_result: str | None = None
    deadline: str | None = None
    availability: str | None = None
    skills: list[ReportedSkill] | None = None
    remove_skills: list[NonNegativeInt] | None = None
    unknown: list[ProfileTopic] | None = None
    declined: list[ProfileTopic] | None = None
    trial: TrialAction | None = None
    schedule: TimeChoice | None = None
    confirm_time: bool = False
    start_now: bool = False

    @property
    def answered(self) -> set[ProfileTopic]:
        topics: set[ProfileTopic] = {item.assessment for item in self.skills or []}
        if self.level and self.level != "retract":
            topics.add("level")
        if self.experience:
            topics.add("experience")
        return topics

    @model_validator(mode="after")
    def consistent_answers(self) -> Self:
        unknown, declined = set(self.unknown or []), set(self.declined or [])
        if unknown & declined or self.answered & (unknown | declined):
            raise ValueError("Conflicting outcomes for one profile question")
        return self

    def to_input(self) -> OnboardingInput:
        return OnboardingInput(
            category=self.category,
            level=self.level,
            experience=self.experience,
            preferred_address=self.preferred_address,
            desired_result=self.desired_result,
            deadline=self.deadline,
            availability=self.availability,
            skills=[
                Observation(item.skill, item.assessment, item.description)
                for item in self.skills or []
            ],
            remove_skills=self.remove_skills or [],
            unknown=self.unknown or [],
            declined=self.declined or [],
            answered=self.answered,
            trial=self.trial,
            schedule=self.schedule.to_input() if self.schedule else None,
            confirm_time=self.confirm_time,
            start_now=self.start_now,
        )
