import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str
    received_at: datetime | None = None


@dataclass(frozen=True)
class ToolExchange:
    call_id: str
    operation_id: UUID
    name: Literal["save_goal", "record_profile"]
    arguments: str
    confirmed: bool


type ConversationItem = HistoryItem | ToolExchange


def is_trial_invitation(text: str) -> bool:
    # Old turns stored the planned action even if the actual question was unrelated.
    question = re.split(r"[.!?\n]", text.strip().removesuffix("?"))[-1].strip()
    return (
        text.strip().endswith("?")
        and text.count("?") == 1
        and bool(
            re.fullmatch(
                r"(?:хочешь|хотите|давай|давайте|готова?|готовы|пойд[её]м|запишемся|встретимся|попробуем|провед[её]м)"
                r"(?:\s+(?:ли|ты|вы|пойти|пройти|провести|записаться|попробовать|на|бесплатный|наш))*"
                r"\s+пробный(?: урок| разговор| звонок| созвон)?"
                r"|(?:would you like|do you want|shall we try|are you ready for)"
                r"(?: to (?:try|book|have))? (?:a |the )?(?:free )?trial(?: lesson| call| session)?",
                question,
                re.IGNORECASE,
            )
        )
    )
