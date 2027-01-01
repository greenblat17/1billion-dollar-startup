from datetime import UTC, datetime
from unittest.mock import Mock

from speaky_agent.domain.profile import Profile, StudentContext
from speaky_agent.runtimes.livekit.onboarding import DialogueState


def state_for(text: str) -> DialogueState:
    workflow = Mock()
    workflow.claim.received_at = datetime.now(UTC)
    state = DialogueState(
        workflow,
        text,
        StudentContext(Profile(None, "для школы", self_reported_cefr="A2"), ()),
        lambda: datetime.now(UTC),
    )
    return state
