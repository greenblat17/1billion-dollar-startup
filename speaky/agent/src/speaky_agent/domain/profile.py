from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from itertools import groupby
from typing import Literal, TypedDict

from .history import HistoryItem, Question
from .history import Topic as Topic

Skill = Literal["speaking", "listening", "grammar", "vocabulary"]
Assessment = Literal["strength", "weakness"]
SelfAssessment = Literal["from_scratch", "A1", "A2", "B1", "B2", "C1", "C2"]
QuestionStatus = Literal["asked", "unknown", "declined", "skipped", "answered"]
QUESTION_GROUPS: tuple[tuple[Topic, ...], ...] = (
    ("level", "experience"),
    ("strength", "weakness"),
)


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

    def questions(
        self, events: Mapping[Topic, QuestionStatus]
    ) -> dict[Topic, QuestionStatus]:
        state = dict(events)
        if self.experience:
            state["experience"] = "answered"
        if self.self_reported_cefr:
            state["level"] = "answered"
            state.setdefault("experience", "skipped")
        for observation in self.self_reported_skills:
            state[observation.assessment] = "answered"
        return state


def next_topics(
    profile: Profile, questions: Mapping[Topic, QuestionStatus]
) -> tuple[Topic, ...]:
    if profile.goal is None:
        return ()
    for group in QUESTION_GROUPS:
        # A concrete obstacle is already enough to explain how a trial helps.
        # Do not mark an unasked strength as answered or declined.
        if "weakness" in group and questions.get("weakness") == "answered":
            return ()
        remaining: tuple[Topic, ...] = tuple(
            topic for topic in group if topic not in questions
        )
        if remaining == ("strength", "weakness") and profile.self_reported_cefr:
            return ("weakness", "strength")
        if remaining:
            return remaining
    return ()


TrialDecision = Literal["intro", "consented", "declined", "stopped"]
TrialState = TrialDecision | Literal["offered"]
TrialIntent = Literal[
    "request", "accept", "decline", "stop", "resume", "decline_exercise"
]
NextStep = (
    Literal[
        "ask_goal", "offer_trial", "offered", "schedule_trial", "declined", "stopped"
    ]
    | tuple[Topic, ...]
)


def trial_decision(
    state: TrialState,
    text: str,
    intent: TrialIntent | None,
    quote: str | None,
    *,
    requested_lesson_quote: str | None = None,
    delivered_invitation: str | None = None,
    invitation_quote: str | None = None,
) -> TrialDecision | None:
    if not source_quote(text, quote):
        return None
    if intent == "stop":
        return "stopped"
    if intent == "decline":
        return "declined"
    if intent == "resume" and state == "stopped":
        return "intro"
    if intent == "request" and source_quote(text, requested_lesson_quote):
        return "consented"
    if (
        intent == "accept"
        and state == "offered"
        and delivered_invitation
        and source_quote(delivered_invitation, invitation_quote)
    ):
        return "consented"
    return None


def next_step(
    profile: Profile, questions: Mapping[Topic, QuestionStatus], trial: TrialState
) -> NextStep:
    if trial in ("stopped", "declined"):
        return trial
    if profile.goal is None:
        return "ask_goal"
    if trial == "consented":
        return "schedule_trial"
    if trial == "offered":
        return "offered"
    return next_topics(profile, questions) or "offer_trial"


@dataclass(frozen=True)
class StudentContext:
    profile: Profile
    history: tuple[HistoryItem, ...]
    question_events: Mapping[Topic, QuestionStatus] = field(
        default_factory=dict[Topic, QuestionStatus]
    )
    trial: TrialState = "intro"

    @property
    def _question_message(self) -> HistoryItem | None:
        if not self.history or self.history[-1].role != "assistant":
            return None
        # Each completed turn starts with user input. Only an explicit
        # continuation can carry an invitation across that boundary.
        for role, messages in groupby(
            reversed(self.history), key=lambda item: item.role
        ):
            if role == "user":
                continue
            message = next((item for item in messages if item.question), None)
            if (
                not message
                or not message.question
                or message.question.topic != "continuation"
            ):
                return message
        return None

    @property
    def last_question(self) -> Question | None:
        message = self._question_message
        return message.question if message else None

    @property
    def delivered_invitation(self) -> str | None:
        message = self._question_message
        if (
            self.trial == "offered"
            and message
            and message.question
            and message.question.topic in ("trial", "trial_practice")
        ):
            return message.text
        return None


def source_quote(text: str, fragment: str | None) -> str | None:
    fragment = (fragment or "").strip()
    if not fragment:
        return None
    if fragment in text:
        return fragment
    start = text.lower().find(fragment.lower())
    original = text[start : start + len(fragment)]
    return original if start >= 0 and original.lower() == fragment.lower() else None


def profile_changes(
    profile: Profile,
    text: str,
    *,
    level: SelfAssessment | Literal["retract"] | None,
    experience: str | None,
    skills: list[Observation],
    corrections: list[Observation],
    outcomes: Mapping[Topic, QuestionStatus],
    level_quote: str | None = None,
    skip_quote: str | None = None,
    preferred_address: str | None = None,
    desired_result: str | None = None,
    deadline: str | None = None,
    availability: str | None = None,
) -> ProfileChanges:
    changes: ProfileChanges = {}
    if (
        outcomes
        and skip_quote
        and text.strip().casefold() == skip_quote.strip().casefold()
    ):
        return changes

    def changed_quote(candidate: str | None, saved: str | None) -> str | None:
        quote = source_quote(text, candidate)
        return quote if quote != saved else None

    if quote := changed_quote(preferred_address, profile.preferred_address):
        changes["preferred_address"] = quote
    if quote := changed_quote(desired_result, profile.desired_result):
        changes["desired_result"] = quote
    if quote := changed_quote(deadline, profile.deadline):
        changes["deadline"] = quote
    if quote := changed_quote(availability, profile.availability):
        changes["availability"] = quote

    if not source_quote(text, level_quote):
        level = None
    if level == "retract":
        if profile.self_reported_cefr:
            changes["self_reported_cefr"] = None
    elif (
        level
        and "level" not in outcomes
        and level != profile.self_reported_cefr
        and (
            level == "from_scratch"
            or level_quote
            and level_quote.upper().translate(str.maketrans("АВС", "ABC")) == level
        )
    ):
        changes["self_reported_cefr"] = level
    if "experience" not in outcomes and (quote := source_quote(text, experience)):
        if not profile.experience:
            changes["experience"] = quote
        elif quote.casefold() not in profile.experience.casefold():
            changes["experience"] = f"{profile.experience}\n{quote}"

    additions = [
        replace(item, description=quote)
        for item in skills
        if item.assessment not in outcomes
        and (quote := source_quote(text, item.description))
    ]
    # One report about speaking does not by itself establish a separate
    # vocabulary weakness. Keep independent evidence, regardless of order.
    speech = {
        item.description
        for item in additions
        if item.skill == "speaking" and item.assessment == "weakness"
    }
    additions = [
        item
        for item in additions
        if not (
            item.skill == "vocabulary"
            and item.assessment == "weakness"
            and any(item.description in quote for quote in speech)
        )
    ]
    corrected = {item.skill for item in additions}
    retained = [
        item
        for item in profile.self_reported_skills
        if item.skill not in corrected or item not in corrections
    ]
    merged = tuple(dict.fromkeys([*retained, *additions]))
    if merged != profile.self_reported_skills:
        changes["self_reported_skills"] = [asdict(item) for item in merged]
    return changes
