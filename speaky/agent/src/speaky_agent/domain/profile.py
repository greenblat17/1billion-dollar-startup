import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from typing import Literal, TypedDict

from .history import ConversationItem

Skill = Literal["speaking", "listening", "grammar", "vocabulary"]
Assessment = Literal["strength", "weakness"]
SelfAssessment = Literal["from_scratch", "A1", "A2", "B1", "B2", "C1", "C2"]
Topic = Literal["experience", "level", "strength", "weakness"]
AskedTopic = Topic | Literal["trial"]
QuestionStatus = Literal["asked", "unknown", "declined", "skipped", "answered"]
QUESTION_GROUPS: tuple[tuple[Topic, ...], ...] = (
    ("experience", "level"),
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
        remaining: tuple[Topic, ...] = tuple(
            topic for topic in group if topic not in questions
        )
        if remaining:
            return remaining
    return ()


def standalone_skip(
    text: str,
    questions: Mapping[Topic, QuestionStatus],
    *,
    unknown: list[Topic] | None,
    declined: list[Topic] | None,
) -> dict[Topic, QuestionStatus]:
    reply = " ".join(text.casefold().split()).rstrip(".!…")
    if reply == "не знаю" and unknown and not declined:
        topics, status = unknown, "unknown"
    elif reply == "не хочу обсуждать" and declined and not unknown:
        topics, status = declined, "declined"
    else:
        return {}
    for group in reversed(QUESTION_GROUPS):
        asked = {topic for topic in group if questions.get(topic) == "asked"}
        if asked:
            return {topic: status for topic in topics if topic in asked}
    return {}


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
    state: TrialState, text: str, intent: TrialIntent | None, quote: str | None
) -> TrialDecision | None:
    if not quote or not _quote(text, quote):
        return None
    if intent == "stop":
        return "stopped"
    if intent == "decline":
        return "declined"
    if intent == "request" or (intent == "accept" and state == "offered"):
        return "consented"
    if intent == "resume" and state == "stopped":
        return "intro"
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
    history: tuple[ConversationItem, ...]
    question_events: Mapping[Topic, QuestionStatus] = field(
        default_factory=dict[Topic, QuestionStatus]
    )
    trial: TrialState = "intro"


def profile_changes(
    profile: Profile,
    text: str,
    *,
    level: SelfAssessment | Literal["retract"] | None,
    experience: str | None,
    skills: list[Observation],
    corrections: list[Observation],
    outcomes: Mapping[Topic, QuestionStatus],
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
    if (
        preferred_address
        and (quote := _quote(text, preferred_address))
        and quote != profile.preferred_address
    ):
        changes["preferred_address"] = quote
    if (
        desired_result
        and (quote := _quote(text, desired_result))
        and quote != profile.desired_result
    ):
        changes["desired_result"] = quote
    if deadline and (quote := _quote(text, deadline)) and quote != profile.deadline:
        changes["deadline"] = quote
    if (
        availability
        and (quote := _quote(text, availability))
        and quote != profile.availability
    ):
        changes["availability"] = quote
    if level == "retract":
        if profile.self_reported_cefr:
            changes["self_reported_cefr"] = None
    elif level and "level" not in outcomes and level != profile.self_reported_cefr:
        pattern = (
            r"с н[уо]ля|с самого начала|from scratch|absolute beginner"
            if level == "from_scratch"
            else rf"\b{level}\b"
        )
        if re.search(pattern, text, re.IGNORECASE):
            changes["self_reported_cefr"] = level
    if (
        experience
        and "experience" not in outcomes
        and (quote := _quote(text, experience))
    ):
        if not profile.experience:
            changes["experience"] = quote
        elif quote.casefold() not in profile.experience.casefold():
            changes["experience"] = f"{profile.experience}\n{quote}"

    additions = [
        replace(item, description=quote)
        for item in skills
        if item.assessment not in outcomes and (quote := _quote(text, item.description))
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


def _quote(text: str, fragment: str) -> str | None:
    if fragment.strip() and (
        match := re.search(re.escape(fragment.strip()), text, re.IGNORECASE)
    ):
        return match.group()
    return None
