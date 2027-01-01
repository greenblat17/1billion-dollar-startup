from dataclasses import asdict, dataclass, field
from typing import Literal, TypedDict

from .history import HistoryItem

Skill = Literal["speaking", "listening", "grammar", "vocabulary"]
Assessment = Literal["strength", "weakness"]
ProfileTopic = Literal["experience", "level", "strength", "weakness"]
QuestionOutcome = Literal["unknown", "declined"]
QuestionOutcomes = dict[ProfileTopic, QuestionOutcome]
type QuestionUpdates = dict[ProfileTopic, QuestionOutcome | None]
SelfAssessment = Literal["from_scratch", "A1", "A2", "B1", "B2", "C1", "C2"]


@dataclass(frozen=True)
class Observation:
    skill: Skill
    assessment: Assessment
    description: str


class ProfileChanges(TypedDict, total=False):
    experience: str
    preferred_address: str
    desired_result: str
    deadline: str
    availability: str
    self_reported_cefr: SelfAssessment | None
    self_reported_skills: list[dict[str, str]]


@dataclass(frozen=True)
class Profile:
    level: str | None
    goal: str | None
    goal_category: str | None = None
    self_reported_cefr: SelfAssessment | None = None
    self_reported_skills: tuple[Observation, ...] = ()
    experience: str | None = None
    preferred_address: str | None = None
    desired_result: str | None = None
    deadline: str | None = None
    availability: str | None = None


TrialState = Literal["intro", "consented", "declined", "stopped"]
TrialAction = Literal["request", "accept", "decline", "stop", "resume"]


@dataclass(frozen=True)
class StudentContext:
    profile: Profile
    history: tuple[HistoryItem, ...]
    trial: TrialState = "intro"
    question_outcomes: QuestionOutcomes = field(default_factory=QuestionOutcomes)

    @property
    def last_reply(self) -> HistoryItem | None:
        if self.history and self.history[-1].role == "assistant":
            return self.history[-1]
        return None

    def trial_decision(self, action: TrialAction | None) -> TrialState | None:
        if action == "stop":
            return "stopped"
        if action == "decline":
            return "declined"
        if action == "resume" and self.trial in ("declined", "stopped"):
            return "intro"
        if action == "request" or (
            action == "accept"
            and self.trial == "intro"
            and self.last_reply is not None
            and self.last_reply.delivery_complete
        ):
            return "consented"
        return None


def apply_question_updates(
    current: QuestionOutcomes, updates: QuestionUpdates, *, confirmed: bool
) -> QuestionOutcomes:
    result = current.copy()
    for topic, outcome in updates.items():
        if outcome is not None:
            result[topic] = outcome
        elif confirmed:
            # A null event retires a previous outcome only after Core confirms the fact.
            result.pop(topic, None)
    return result


def profile_changes(
    profile: Profile,
    *,
    level: SelfAssessment | Literal["retract"] | None,
    experience: str | None,
    skills: list[Observation],
    remove_skills: list[int],
    preferred_address: str | None,
    desired_result: str | None,
    deadline: str | None,
    availability: str | None,
) -> ProfileChanges:
    changes: ProfileChanges = {}
    if level == "retract":
        if profile.self_reported_cefr:
            changes["self_reported_cefr"] = None
    elif level and level != profile.self_reported_cefr:
        changes["self_reported_cefr"] = level
    if experience and experience != profile.experience:
        changes["experience"] = experience
    if preferred_address and preferred_address != profile.preferred_address:
        changes["preferred_address"] = preferred_address
    if desired_result and desired_result != profile.desired_result:
        changes["desired_result"] = desired_result
    if deadline and deadline != profile.deadline:
        changes["deadline"] = deadline
    if availability and availability != profile.availability:
        changes["availability"] = availability
    retained = [
        item
        for index, item in enumerate(profile.self_reported_skills)
        if index not in remove_skills
    ]
    merged = tuple(dict.fromkeys([*retained, *skills]))
    if merged != profile.self_reported_skills:
        changes["self_reported_skills"] = [asdict(item) for item in merged]
    return changes
