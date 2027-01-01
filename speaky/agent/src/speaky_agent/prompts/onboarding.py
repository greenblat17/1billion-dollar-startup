from types import MappingProxyType

from . import channel_prompt, read_prompt


def _load(name: str) -> str:
    return read_prompt(f"workflows/onboarding/{name}.md")


SASHA = channel_prompt("text") + "\n\n" + _load("WORKFLOW")
EXTRACT = _load("extract") + "\n\n" + _load("extract_json")
VERIFY = _load("verify")
INSPECT = _load("inspect")
NO_CONSENT = _load("no_consent")
STAGES = MappingProxyType(
    {
        name: _load(name)
        for name in (
            "ask_goal",
            "level",
            "experience",
            "strength",
            "weakness",
            "offer_trial",
            "offered",
            "schedule_trial",
            "confirm_time",
            "declined",
            "stopped",
            "reply",
            "support",
            "wording",
        )
    }
)
TIME_ISSUES = MappingProxyType(
    {
        name: _load(f"time_{name.lower()}")
        for name in ("INVALID", "PERIOD", "ZONE", "NOW")
    }
)
