from types import MappingProxyType

from . import channel_prompt, read_prompt


def _load(name: str) -> str:
    return read_prompt(f"workflows/onboarding/{name}.md")


SASHA = channel_prompt("text") + "\n\n" + _load("WORKFLOW")
TOOLS = _load("extract")
REPLY = _load("output")
BOOK_TRIAL = _load("book_trial")
TRIAL_REPLY = channel_prompt("text") + "\n\n" + _load("trial_reply")
NO_CONSENT = _load("no_consent")
STAGES = MappingProxyType(
    {
        name: _load(name)
        for name in (
            "ask_goal",
            "intro",
            "schedule_trial",
            "confirm_time",
            "declined",
            "stopped",
        )
    }
)
TIME_ISSUES = MappingProxyType(
    {
        name: _load(f"time_{name.lower()}")
        for name in ("INVALID", "PERIOD", "ZONE", "NOW")
    }
)
