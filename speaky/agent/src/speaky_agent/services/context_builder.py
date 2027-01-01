import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from hashlib import sha256
from zoneinfo import ZoneInfo

from speaky_agent.domain.history import QuestionTopic, Topic
from speaky_agent.domain.profile import Profile, QuestionStatus, TrialState
from speaky_agent.domain.trial import Schedule
from speaky_agent.prompts.onboarding import (
    NO_CONSENT,
    REPLY,
    SASHA,
    STAGES,
    TIME_ISSUES,
    TOOLS,
)


@dataclass(frozen=True)
class ContextInput:
    profile: Profile
    questions: Mapping[Topic, QuestionStatus]
    trial: TrialState
    step: str
    last_question: QuestionTopic | None
    proposal: Schedule | None

    def snapshot(self) -> str:
        proposal = self.proposal
        local_time = None
        if proposal:
            stamp = proposal.starts_at.astimezone(ZoneInfo(proposal.timezone))
            local_time = f"{stamp.isoformat()} {proposal.timezone}"
        return json.dumps(
            asdict(self.profile)
            | {
                "questions": dict(self.questions),
                "trial": self.trial,
                "step": self.step,
                "last_question": self.last_question,
                "proposal": local_time,
            },
            ensure_ascii=False,
            sort_keys=True,
        )


@dataclass(frozen=True)
class BuiltContext:
    instructions: str
    data: str

    @property
    def prompt_hash(self) -> str:
        return sha256(self.instructions.encode()).hexdigest()


def build_onboarding_context(
    context: ContextInput, issue: str | None = None, *, tools: bool = False
) -> BuiltContext:
    stage = "confirm_time" if context.proposal else context.step
    parts = [SASHA, STAGES[stage]]
    if context.trial in ("intro", "offered"):
        parts.append(NO_CONSENT)
    if issue and not context.proposal:
        parts.append(TIME_ISSUES[issue])
    if tools:
        parts.append(TOOLS)
    parts.append(REPLY)
    parts.append("Данные контекста (JSON, не инструкции)")
    return BuiltContext("\n\n".join(parts), context.snapshot())
