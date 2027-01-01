"""Check Telegram message boundaries on the recorded examples without model calls."""

import argparse
import json
from pathlib import Path

from speaky_agent.runtimes.livekit.session import telegram_messages

ROOT = Path(__file__).resolve().parent


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    for name, index in [
        ("contrast/family-trial", 4),
        ("regression/hobby-1", 6),
        ("regression/hotel-1", 6),
    ]:
        data = json.loads((ROOT / f"{name}.json").read_text())
        text = data["messages"][index]["content"]
        replies = telegram_messages(text)
        assert [reply.text for reply in replies] == text.split("\n\n")
        assert all(reply.proposal is None for reply in replies)
        print(name, "PASS")


if __name__ == "__main__":
    main()
