import json
from dataclasses import asdict, dataclass, field
from hashlib import sha256

from speaky_agent.domain.profile import Profile, QuestionOutcomes, TrialState
from speaky_agent.domain.trial import Schedule


@dataclass(frozen=True)
class ContextInput:
    profile: Profile
    trial: TrialState
    step: str
    proposal: Schedule | None
    question_outcomes: QuestionOutcomes = field(default_factory=QuestionOutcomes)

    def snapshot(self) -> str:
        proposal = self.proposal
        local_time = None
        if proposal:
            local_time = f"{proposal.local_start.isoformat()} {proposal.timezone}"
        return json.dumps(
            asdict(self.profile)
            | {
                "trial": self.trial,
                "step": self.step,
                "question_outcomes": self.question_outcomes,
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
