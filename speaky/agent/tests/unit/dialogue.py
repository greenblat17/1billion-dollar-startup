from datetime import UTC, datetime
from unittest.mock import Mock

from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.runtimes.livekit.onboarding import DialogueState, Reading


def state_for(text: str, **reading: object) -> DialogueState:
    workflow = Mock()
    workflow.claim.received_at = datetime.now(UTC)
    state = DialogueState(
        workflow,
        text,
        StudentContext(Profile(None, "для школы", self_reported_cefr="A2"), ()),
        lambda: datetime.now(UTC),
    )
    state.reading = Reading.model_validate(
        dict(
            act="ordinary",
            trial_intent=None,
            trial_quote=None,
            time="none",
            rejected=[],
        )
        | reading
    )
    return state
