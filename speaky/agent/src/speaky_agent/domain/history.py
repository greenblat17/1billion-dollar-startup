import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

Topic = Literal["experience", "level", "strength", "weakness"]


@dataclass(frozen=True)
class HistoryItem:
    role: Literal["user", "assistant"]
    text: str
    received_at: datetime | None = None
    invited_to_trial: bool = False
    profile_question: Topic | None = None


@dataclass(frozen=True)
class ToolExchange:
    call_id: str
    operation_id: UUID
    name: Literal["save_goal", "record_profile"]
    arguments: str
    confirmed: bool


type ConversationItem = HistoryItem | ToolExchange


def _direct_invitation(text: str) -> bool:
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


InvitationTopic = Literal["trial", "trial_practice"]

# A question about the lesson or the student's preferences is not an invitation.
_TRIAL = r"на бесплатном пробном уроке"
_LESSON = rf"{_TRIAL} (?:вместе )?"
_ACTION = r"(?:поговорить|потренировать(?:ся)?|разыграть|разобрать|отработать|обсудить)"
_TRY = rf"(?:вместе |немного )?(?:{_ACTION}|отвечать|ответить|объяснить|сказать|вслух [а-яё]+ть)"
_TOGETHER = (
    rf"(?:попробуем {_TRY}|потренируем(?:ся)?|разыграем|разберём|отработаем|обсудим)"
)
_PURPOSE = r"(?:, как)?(?: (?:[а-яё]+(?:-[а-яё]+)*|[abc][12]))*"
_PRACTICE = re.compile(
    rf"(?:хочешь|хотите) {_LESSON}(?:попробовать {_TRY}|{_ACTION}){_PURPOSE}"
    rf"|(?:хочешь|хотите) (?:вместе )?{_ACTION}{_PURPOSE} {_TRIAL}"
    rf"|(?:давай(?:те)? )?{_LESSON}{_TOGETHER}{_PURPOSE}(?: [—–-] (?:хочешь|хотите))?",
    re.IGNORECASE,
)
_AMBIGUOUS = re.compile(
    r"\b(?:или|либо|если|нет|не|вместо|сколько|зачем|когда|цен(?:а|ы|у|е|ой|ах)|стоимость|"
    r"стоит|тариф\w*|оплат\w*|сегодня|завтра|вечером|утром|днём|время|длится|подписк\w*|"
    r"понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье)\b",
    re.IGNORECASE,
)


def invitation_topic(text: str) -> InvitationTopic | None:
    if _direct_invitation(text):
        return "trial"
    if not text.endswith("?") or text.count("?") != 1:
        return None
    question = re.split(r"[.!\n]", text[:-1])[-1].strip()
    if _PRACTICE.fullmatch(question) and not _AMBIGUOUS.search(question):
        return "trial_practice"
    return None
