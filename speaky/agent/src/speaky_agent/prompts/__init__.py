from functools import cache
from importlib.resources import files
from typing import Literal

type Channel = Literal["text", "voice"]


def read_prompt(path: str) -> str:
    text = files(__package__).joinpath(path).read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"Empty prompt: {path}")
    return text


_AGENT = "\n\n".join(
    read_prompt(f"agent/{name}.md")
    for name in ("IDENTITY", "SOUL", "AGENT", "TEACHING")
)


@cache
def channel_prompt(channel: Channel) -> str:
    path = {"text": "channels/text.md", "voice": "channels/voice.md"}[channel]
    return f"{_AGENT}\n\n{read_prompt(path)}"
