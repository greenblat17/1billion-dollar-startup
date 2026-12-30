import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from typing import Literal, TypedDict

from .history import ConversationItem, HistoryItem, InvitationTopic
from .history import Topic as Topic

Skill = Literal["speaking", "listening", "grammar", "vocabulary"]
Assessment = Literal["strength", "weakness"]
SelfAssessment = Literal["from_scratch", "A1", "A2", "B1", "B2", "C1", "C2"]
AskedTopic = Topic | InvitationTopic
QuestionStatus = Literal["asked", "unknown", "declined", "skipped", "answered"]
QUESTION_GROUPS: tuple[tuple[Topic, ...], ...] = (
    ("level", "experience"),
    ("strength", "weakness"),
)
_CEFR_LETTERS = str.maketrans("АВСавс", "ABCabc")


def normalize_cefr_tokens(text: str) -> str:
    """Match Cyrillic lookalikes only in CEFR tokens, keeping quotes verbatim."""
    return re.sub(
        r"\b[АВСавс](?=[12]\b)",
        lambda match: match[0].translate(_CEFR_LETTERS),
        text,
    )


@dataclass(frozen=True)
class Observation:
    skill: Skill
    assessment: Assessment
    description: str


class ProfileChanges(TypedDict, total=False):
    experience: str
    preferred_address: str
    desired_result: str
    deadline: str
    availability: str
    self_reported_cefr: SelfAssessment | None
    self_reported_skills: list[dict[str, str]]


@dataclass(frozen=True)
class Profile:
    level: str | None
    goal: str | None
    goal_category: str | None = None
    self_reported_cefr: SelfAssessment | None = None
    self_reported_skills: tuple[Observation, ...] = ()
    experience: str | None = None
    preferred_address: str | None = None
    desired_result: str | None = None
    deadline: str | None = None
    availability: str | None = None

    def questions(
        self, events: Mapping[Topic, QuestionStatus]
    ) -> dict[Topic, QuestionStatus]:
        state = dict(events)
        if self.experience:
            state["experience"] = "answered"
        if self.self_reported_cefr:
            state["level"] = "answered"
            state.setdefault("experience", "skipped")
        for observation in self.self_reported_skills:
            state[observation.assessment] = "answered"
        return state


def next_topics(
    profile: Profile, questions: Mapping[Topic, QuestionStatus]
) -> tuple[Topic, ...]:
    if profile.goal is None:
        return ()
    for group in QUESTION_GROUPS:
        # A concrete obstacle is already enough to explain how a trial helps.
        # Do not mark an unasked strength as answered or declined.
        if "weakness" in group and questions.get("weakness") == "answered":
            return ()
        remaining: tuple[Topic, ...] = tuple(
            topic for topic in group if topic not in questions
        )
        if remaining == ("strength", "weakness") and profile.self_reported_cefr:
            return ("weakness", "strength")
        if remaining:
            return remaining
    return ()


def explicit_level_skip(text: str) -> Literal["unknown", "declined"] | None:
    # A qualified answer can arrive before we have asked about the level.
    message = " ".join(text.casefold().split())
    if re.search(
        r"(?:^|[.!?,;]\s*)(?:я )?(?:свой )?(?:уровень (?:английского )?не знаю|"
        r"не знаю (?:свой )?уровень|i don['’]t know my level)(?=$|[.!?,;])",
        message,
    ):
        return "unknown"
    if re.search(
        r"\b(?:не (?:хочу|буду) (?:угадывать|оценивать) (?:свой )?уровень|"
        r"(?:про |на какой (?:это )?)?уровень(?: тянет)?[, —]+(?:даже )?"
        r"(?:гадать не буду|не буду гадать)|i (?:won['’]t|don['’]t want to) guess my level)"
        r"(?=$|[.!?,;])",
        message,
    ):
        return "declined"
    return None


def expresses_skip(quote: str) -> bool:
    return bool(
        re.search(
            r"\b(?:не (?:знаю|уверен[аы]?|могу сказать|помню|хочу|буду)|без понятия|"
            r"пропуст\w*|затрудняюсь|skip|not sure|no idea|don['’]t (?:know|want))\b",
            quote,
            re.IGNORECASE,
        )
    )


def standalone_skill_refusal(
    text: str, questions: Mapping[Topic, QuestionStatus]
) -> dict[Topic, QuestionStatus]:
    reply = " ".join(text.casefold().split()).rstrip(".!…")
    if not re.fullmatch(r"(?:я )?не (?:хочу|буду) обсуждать (?:свои )?навыки", reply):
        return {}
    # A named refusal covers both sides, even if only one was asked.
    topics: tuple[Topic, ...] = ("strength", "weakness")
    return {
        topic: "declined" for topic in topics if questions.get(topic) in (None, "asked")
    }


def standalone_skip(
    text: str,
    questions: Mapping[Topic, QuestionStatus],
    *,
    unknown: list[Topic] | None,
    declined: list[Topic] | None,
) -> dict[Topic, QuestionStatus]:
    reply = " ".join(text.casefold().split()).rstrip(".!…")
    if reply == "не знаю" and unknown and not declined:
        topics, status = unknown, "unknown"
    elif reply == "не хочу обсуждать" and declined and not unknown:
        topics, status = declined, "declined"
    else:
        return {}
    for group in reversed(QUESTION_GROUPS):
        asked = {topic for topic in group if questions.get(topic) == "asked"}
        if asked:
            return {topic: status for topic in topics if topic in asked}
    return {}


TrialDecision = Literal["intro", "consented", "declined", "stopped"]
TrialState = TrialDecision | Literal["offered"]
TrialIntent = Literal[
    "request", "accept", "decline", "stop", "resume", "decline_exercise"
]
NextStep = (
    Literal[
        "ask_goal", "offer_trial", "offered", "schedule_trial", "declined", "stopped"
    ]
    | tuple[Topic, ...]
)


_TRIAL_REQUEST = re.compile(
    r"\b(?:(?:запиши(?:те)?|записаться|записать|забронируй(?:те)?|хочу|"
    r"хотел[аи]? бы|давай(?:те)?|можно|мне бы|готов[аы]?|сразу)"
    r"(?: (?:меня|мне|сразу|записаться|попасть|пройти|попробовать|на|бесплатный)|, пожалуйста,?)*"
    r" (?:пробн(?:ый|ое|ую)|триал)"
    r"|(?:book|schedule|sign me up|let['’]s|want|like|love|try|(?:can|could) (?:we|i|you))"
    r"(?: (?:to|do|book|schedule|try|for|a|the|free))* trial)\b",
    re.IGNORECASE,
)
_TRIAL_DOUBT = re.compile(
    r"\b(?:сколько|как(?! (?:раз|можно скорее)\b)|когда|где|если|узнать|подробнее|"
    r"отмен\w*|перен\w*|how|what|when|where|why|if|know|cancel|reschedule)\b",
    re.IGNORECASE,
)
_OPTIONAL_REFUSAL = re.compile(
    r"(?:я )?не хочу "
    r"(?:(?:делать |выполнять )?упражнени(?:й|я|е)|"
    r"обсуждать(?: уровень| опыт| трудности| сильные стороны)?)"
    r" *[,;.!—–] *",
    re.IGNORECASE,
)
_TRIAL_REFUSAL = re.compile(
    r"\b(?:нет|позже|стоп|остановись|остановитесь|отказываюсь|передумал[аи]?|"
    r"не (?:хочу|буду|пойду|сейчас|надо|готов\w*|могу|запи\w*|давай\w*|сразу)|"
    r"no|not|stop|later|decline|cannot|can['’]t|don['’]t|won['’]t)\b",
    re.IGNORECASE,
)
_TRIAL_REPLY = re.compile(
    r"(?:да|ага|хорошо|конечно|согласен|согласна|ладно|окей|ок|давай(?:те)?(?: попробуем)?|хочу|запиши(?:те)? меня|"
    r"yes|yeah|sure|okay|ok|absolutely|please|let['’]s do it|sign me up)",
    re.IGNORECASE,
)
_TIME_REPLY = re.compile(
    r"(?:(?:завтра|сегодня|tomorrow|today) ?)?"
    r"(?:(?:в |at )?\d{1,2}(?::\d{2})?(?: утра| вечера| am| pm)?"
    r"(?: (?:по (?-i:[А-ЯЁ][а-яё-]+)|по [а-яё]+скому времени|(?:по )?мск|"
    r"(?:utc|gmt)(?:[+-]\d{1,2}(?::\d{2})?)?|[a-z]+/[a-z_]+|[a-z]+ time))?)?",
    re.IGNORECASE,
)


def _consent_text(text: str) -> str:
    # Preserve the boundaries of Telegram messages during consent checks.
    return ", ".join(
        " ".join(line.split()) for line in text.splitlines() if line.strip()
    )


def standalone_trial_request(text: str) -> bool:
    # Only route to the tool. A matching, supported quote is still required.
    return bool(_TRIAL_REQUEST.fullmatch(_consent_text(text).rstrip(".!")))


def _supports_consent(text: str, quote: str, *, reply: bool) -> bool:
    # Validate the surrounding message too. A model may quote only the positive
    # fragment of a question, a refusal or a request for something else.
    message = _consent_text(text)
    fragment = _consent_text(quote).casefold()
    if not reply and (skip := _OPTIONAL_REFUSAL.match(message)):
        message = message[skip.end() :]
        fragment = fragment.removeprefix(skip.group().casefold())
    if _TRIAL_REFUSAL.search(message) or _TRIAL_REFUSAL.search(
        message.replace(", ", " ")
    ):
        return False
    if reply:
        first, *rest = re.split(r"\s*,\s*", message.rstrip(".!"))
        if (
            _TRIAL_REPLY.fullmatch(first)
            and first.casefold() == fragment.partition(",")[0].rstrip(" .!")
            and all(
                _TRIAL_REPLY.fullmatch(part) or _TIME_REPLY.fullmatch(part)
                for part in rest
            )
        ):
            return True
    fragment = fragment.strip(" .!?")
    for sentence in re.split(r"[.!?]", message.casefold()):
        start = sentence.find(fragment)
        if start < 0 or _TRIAL_DOUBT.search(sentence):
            continue
        request = _TRIAL_REQUEST.search(sentence, start)
        if request and request.start() < start + len(fragment) and len(fragment) >= 3:
            return True
    return False


def _correcting_level(text: str, quote: str, level: SelfAssessment | None) -> bool:
    # A standalone "стоп" still stops. The exception is a single correction
    # introduced by "стоп," with a verified replacement of the prior level.
    if not level or quote.strip().casefold() != "стоп":
        return False
    lead, comma, rest = text.strip().casefold().partition(",")
    if lead != "стоп" or not comma or _TRIAL_REFUSAL.search(rest):
        return False
    if re.search(
        r"\b(?:хватит|достаточно|останов\w*|закончи\w*|перестан\w*|не|без)\b", rest
    ):
        return False
    return bool(
        re.fullmatch(
            r" *(?:(?:я )?(?:ошибся|ошиблась|перепутал[а]?|(?:пере)?проверил[а]?|"
            r"посмотрел[а]?|открыл[а]?)(?: +[а-яё-]+){0,6}[.,] *)?"
            rf"(?:у меня|мой уровень) +{level}"
            r"(?:, (?:это|а) (?:[а-яё-]+ +){0,6}[A-C][12])?[.!]?",
            normalize_cefr_tokens(rest),
            re.IGNORECASE,
        )
    )


_FINAL_STOP = re.compile(
    r"(?:^\s*|[.!]\s+|\n[ \t]*)((?:больше )?не (?:задавай(?:те)? вопросов|спрашивай(?:те)?|пиши(?:те)?)"
    r"(?: больше)?|вопросов больше не надо|стоп|остановись|остановитесь)[.!]*\s*$",
    re.IGNORECASE,
)


def trial_decision(
    state: TrialState,
    text: str,
    intent: TrialIntent | None,
    quote: str | None,
    *,
    reply_to_offer: bool = False,
    corrected_level: SelfAssessment | None = None,
) -> TrialDecision | None:
    if not quote:
        return None
    if not _quote(text, quote):
        # The model can splice sentences around a correction. For a stop
        # only, verify the final standalone command against both originals.
        if intent == "stop":
            command = _FINAL_STOP.search(text)
            cited = _FINAL_STOP.search(quote)
            if command and cited and command[1].casefold() == cited[1].casefold():
                return "stopped"
        return None
    if intent == "stop":
        if state == "intro" and _correcting_level(text, quote, corrected_level):
            return None
        return "stopped"
    if intent == "decline" or (
        intent == "decline_exercise"
        and re.match(
            r"^(?:я )?(?:(?:на )?пробный(?: урок)? (?:пока )?не хочу|"
            r"(?:пока )?не хочу (?:на )?пробный(?: урок)?)(?=$|[,!.;\n])",
            text.strip(),
            re.IGNORECASE,
        )
    ):
        return "stopped" if _FINAL_STOP.search(text) else "declined"
    if intent == "request" or (intent == "accept" and state == "offered"):
        if _supports_consent(text, quote, reply=intent == "accept" and reply_to_offer):
            return "consented"
        return None
    if intent == "resume" and state == "stopped":
        return "intro"
    return None


def next_step(
    profile: Profile, questions: Mapping[Topic, QuestionStatus], trial: TrialState
) -> NextStep:
    if trial in ("stopped", "declined"):
        return trial
    if profile.goal is None:
        return "ask_goal"
    if trial == "consented":
        return "schedule_trial"
    if trial == "offered":
        return "offered"
    return next_topics(profile, questions) or "offer_trial"


_LOSS = re.compile(
    r"\b(?:умер(?:ла|ли)?|скончал(?:ся|ась|ись)|погиб(?:ла|ли)?|"
    r"не стало (?:мамы|папы|отца|матери|брата|сестры|мужа|жены|друга|подруги)|"
    r"похорон(?:ы|ах|ам)|соболезновани[ея]|passed away|died|bereavement|condolences)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class StudentContext:
    profile: Profile
    history: tuple[ConversationItem, ...]
    question_events: Mapping[Topic, QuestionStatus] = field(
        default_factory=dict[Topic, QuestionStatus]
    )
    trial: TrialState = "intro"

    @property
    def can_accept_short_reply(self) -> bool:
        # A profile correction or acknowledgement can leave the offer open.
        # Another question gives a bare yes a different possible meaning.
        if self.trial != "offered":
            return False
        for item in reversed(self.history):
            if not isinstance(item, HistoryItem):
                continue
            if item.role == "user" and _LOSS.search(item.text):
                return False
            if "?" in item.text or "？" in item.text:
                return item.role == "assistant" and item.invited_to_trial
        return False

    def support_after_loss(self, text: str) -> Literal["support", "wording"] | None:
        if _TRIAL_REQUEST.search(text) or self.trial == "consented":
            return None
        if _LOSS.search(text):
            return "support"
        # A delivered offer to help with wording owns the next short yes,
        # even if a trial invitation was delivered earlier.
        if not re.fullmatch(
            r"(?:да|ага|хорошо|конечно|давай(?:те)?|хочу|помоги(?:те)?|yes|sure|please)"
            r"(?:,? (?:пожалуйста|спасибо|помоги(?:те)?|please))?",
            _consent_text(text).rstrip(".!"),
            re.IGNORECASE,
        ):
            return None
        messages = [item for item in self.history if isinstance(item, HistoryItem)]
        if len(messages) < 2:
            return None
        disclosure, response = messages[-2:]
        if (
            disclosure.role == "user"
            and _LOSS.search(disclosure.text)
            and response.role == "assistant"
            and not response.invited_to_trial
            and not response.profile_question
            and (
                response.text.rstrip().endswith(("?", "？"))
                or re.search(
                    r"\b(?:помо(?:гу|чь)|подобрать|help)\b",
                    response.text,
                    re.IGNORECASE,
                )
            )
        ):
            return "wording"
        return None

    def acknowledges_answer(self, text: str) -> bool:
        if self.trial != "intro" or text.strip().casefold().rstrip(".!") not in {
            "да",
            "понятно",
            "ага",
            "ясно",
            "ок",
            "хорошо",
        }:
            return False
        messages = [item for item in self.history if isinstance(item, HistoryItem)]
        if len(messages) < 2:
            return False
        interruption, answer = messages[-2:]
        return (
            interruption.role == "user"
            and ("?" in interruption.text or "？" in interruption.text)
            and answer.role == "assistant"
            and "?" not in answer.text
            and "？" not in answer.text
        )

    @property
    def interrupted_first_difficulty(self) -> bool:
        messages = [item for item in self.history if isinstance(item, HistoryItem)]
        return (
            len(messages) >= 3
            and messages[-3].profile_question == "weakness"
            and not any(item.profile_question == "weakness" for item in messages[:-3])
        )

    def defers_invitation(self, text: str) -> bool:
        if self.trial != "offered" or not self.history:
            return False
        previous = self.history[-1]
        if (
            not isinstance(previous, HistoryItem)
            or previous.role != "assistant"
            or not previous.invited_to_trial
        ):
            return False
        reply = " ".join(text.casefold().split()).rstrip(".!")
        return bool(
            re.fullmatch(
                r"(?:нет(?:,? спасибо)?|(?:нет,? )?(?:не сейчас|позже|потом)|"
                r"(?:с пробным(?: уроком)? )?(?:пока )?подожду|"
                r"no(?:,? thanks)?|not now|maybe later)",
                reply,
            )
        )


def _reports_level(text: str, level: SelfAssessment) -> bool:
    if level == "from_scratch":
        return bool(
            re.search(
                r"с н[уо]ля|с самого начала|from scratch|absolute beginner", text, re.I
            )
        )
    # Check the clause containing the model's choice. A separate target or
    # another person's level must not disqualify the learner's own answer.
    for clause in re.split(r"[,;.!?\n]", normalize_cefr_tokens(text)):
        match = re.search(rf"\b{level}\b", clause, re.I)
        if match and not re.search(
            r"\b(?:хочу|хотел[аи]? бы|цель|нужен|желаемый|target|want|aim|goal)\b|"
            r"\bу\s+(?!меня\b)\w+|\b(?:не|not)\s*$",
            clause[: match.start()],
            re.I,
        ):
            return True
    return False


def profile_changes(
    profile: Profile,
    text: str,
    *,
    level: SelfAssessment | Literal["retract"] | None,
    experience: str | None,
    skills: list[Observation],
    corrections: list[Observation],
    outcomes: Mapping[Topic, QuestionStatus],
    skip_quote: str | None = None,
    preferred_address: str | None = None,
    desired_result: str | None = None,
    deadline: str | None = None,
    availability: str | None = None,
) -> ProfileChanges:
    changes: ProfileChanges = {}
    if (
        outcomes
        and skip_quote
        and text.strip().casefold() == skip_quote.strip().casefold()
    ):
        return changes
    if (
        preferred_address
        and (quote := _quote(text, preferred_address))
        and quote != profile.preferred_address
    ):
        changes["preferred_address"] = quote
    if (
        desired_result
        and (quote := _quote(text, desired_result))
        and quote != profile.desired_result
    ):
        changes["desired_result"] = quote
    if deadline and (quote := _quote(text, deadline)) and quote != profile.deadline:
        changes["deadline"] = quote
    if (
        availability
        and (quote := _quote(text, availability))
        and quote != profile.availability
    ):
        changes["availability"] = quote
    if level == "retract":
        if profile.self_reported_cefr:
            changes["self_reported_cefr"] = None
    elif (
        level
        and "level" not in outcomes
        and level != profile.self_reported_cefr
        and _reports_level(text, level)
    ):
        changes["self_reported_cefr"] = level
    if (
        experience
        and "experience" not in outcomes
        and (quote := skill_quote(text, experience))
    ):
        if not profile.experience:
            changes["experience"] = quote
        elif quote.casefold() not in profile.experience.casefold():
            changes["experience"] = f"{profile.experience}\n{quote}"

    additions = [
        replace(item, description=quote)
        for item in skills
        if item.assessment not in outcomes
        and (quote := observation_quote(text, item.description, item.assessment))
        and (item.skill != "listening" or _supports_listening(text, quote))
    ]
    # One report about speaking does not by itself establish a separate
    # vocabulary weakness. Keep independent evidence, regardless of order.
    speech = {
        item.description
        for item in additions
        if item.skill == "speaking" and item.assessment == "weakness"
    }
    additions = [
        item
        for item in additions
        if not (
            item.skill == "vocabulary"
            and item.assessment == "weakness"
            and any(item.description in quote for quote in speech)
        )
    ]
    corrected = {item.skill for item in additions}
    retained = [
        item
        for item in profile.self_reported_skills
        if item.skill not in corrected or item not in corrections
    ]
    merged = tuple(dict.fromkeys([*retained, *additions]))
    if merged != profile.self_reported_skills:
        changes["self_reported_skills"] = [asdict(item) for item in merged]
    return changes


def _quote(text: str, fragment: str) -> str | None:
    if fragment.strip() and (
        match := re.search(re.escape(fragment.strip()), text, re.IGNORECASE)
    ):
        return match.group()
    return None


def skill_quote(text: str, fragment: str) -> str | None:
    if exact := _quote(text, fragment):
        return exact
    # Some tools add quotation marks around an otherwise verbatim observation.
    words = fragment.strip()
    if len(words) >= 3 and words[0] + words[-1] in ("«»", "“”", '""'):
        return _quote(text, words[1:-1])
    return None


_ASPIRATION = re.compile(
    r"\b(?:(?:хочу|нужно|хотел[аи]? бы|планирую) (?:немного )?"
    r"(?:подтянуть|улучшить|прокачать|развить|повысить|научиться)|"
    r"(?:want|need|would like) to (?:improve|learn|develop))\b"
    r"[^,;.!?\n]*?(?=[,;.!?\n]|\s+(?:потому что|так как|because)\b|$)",
    re.IGNORECASE,
)
_CAUSE = re.compile(
    r",?\s*(?:потому что|так как|because)\s+([^.;!?\n]+)", re.IGNORECASE
)


def observation_quote(text: str, fragment: str, assessment: Assessment) -> str | None:
    quote = skill_quote(text, fragment)
    if not quote:
        return None
    # A score says how the attempt went, not which part needs work.
    if assessment == "weakness" and re.fullmatch(
        r"(?:(?:пока|всего|только|застрял[аи]? на|получил[аи]?|набрал[аи]?)\s+)?"
        r"\d+(?:[.,]\d+)?(?:\s*(?:балл(?:а|ов)?|%|из \d+|/\d+))?[.!]?",
        quote,
        re.I,
    ):
        return None
    start = text.index(quote)
    for wish in _ASPIRATION.finditer(text):
        if wish.end() <= start or wish.start() >= start + len(quote):
            continue
        if assessment == "strength":
            return None
        # A wish can be quoted without its reason. Accept only an explicit
        # obstacle from that same sentence, never a deadline or a goal.
        reason = _CAUSE.match(text, wish.end())
        if not reason or not situational_obstacle(text, reason[1]):
            return None
        if not re.search(
            r"\b(?:нить|смысл|мысль|реч\w*|слов\w*|говор\w*|ответ\w*|понима\w*|"
            r"слыша\w*|слух|understand|speak|hear|reply|words?)\b",
            reason[1],
            re.IGNORECASE,
        ):
            return None
        return reason[1].strip()
    return quote


def reported_setback(text: str, experience: str | None, result: str | None) -> bool:
    if not experience or not result:
        return False
    scene = skill_quote(text, experience)
    outcome = observation_quote(text, result, "weakness")
    if (
        not scene
        or not outcome
        or re.search(
            r"\bне (?:пробовал|сдавал|проходил|участвовал)[аи]?\b", outcome, re.I
        )
    ):
        return False
    # Adjacent quotes may share a clause. Each must add its own evidence.
    start = text.index(scene)
    later = text.index(outcome)
    return start < later and start + len(scene) < later + len(outcome)


def situational_obstacle(
    text: str, fragment: str, *, experience: str | None = None
) -> bool:
    # Generic "other" may be just a goal, a refusal, or an anecdote. Only
    # shortcut this turn for explicit difficulty, never infer a Core skill.
    quote = skill_quote(text, fragment)
    if not quote:
        return False
    start = text.index(quote)
    clause = re.split(r"[.!?;\n]", text[:start])[-1] + quote
    if re.search(
        r"\b(?:не (?:хочу|буду|боюсь|теряю|путаюсь|запутал\w*|(?:трудн|сложн)(?:о|ее))|"
        r"больше не|уже не|без проблем|no longer|not (?:hard|difficult))\b",
        clause,
        re.IGNORECASE,
    ):
        return False
    # A misunderstanding can arrive as two quotes: what was said and
    # the learner's contrasting interpretation, not a language skill.
    if experience and (scene := skill_quote(text, experience)):
        link = re.search(rf"{re.escape(scene)}\s*,\s*(а|но)?\s*$", text[:start], re.I)
        if (
            link
            and (link[1] or re.search(r"\b(?:по)?просил[аи]?\b", scene, re.I))
            and re.match(
                r"я (?:поняла?|решила?|подумала?|услышала?),?\s+что\b", quote, re.I
            )
        ):
            return True
    # Feedback can be quoted separately from the learner's difficulty
    # locating the problem. Keep the two in the same statement.
    if re.match(
        r"\s*,\s*(?:а|но) я (?:сам[а]? )?не (?:вижу|понимаю|знаю),? (?:где|как|почему)\b",
        text[start + len(quote) :],
        re.IGNORECASE,
    ):
        return True
    return bool(
        re.search(
            r"\b(?:(?:трудн|сложн)(?:о|ее)|не (?:могу|получается|удаётся)|теряю|путаюсь|"
            r"не знаю,? как \w+ть(?:ся)?|"
            r"не смогу (?:объяснить|описать|понять|сказать|спросить|ответить)|"
            r"боюсь (?:перепутать|не понять|не расслышать|не суметь объяснить)|"
            r"запутал\w*|растерял\w*|struggle|can['’]t|cannot|difficult)\b",
            quote,
            re.IGNORECASE,
        )
    )


_WRITTEN = re.compile(
    r"\b(?:меню|письм\w*|переписк\w*|текст\w*|чита\w*|прочита\w*|"
    r"written|texts?|emails?|reading|menus?)\b",
    re.IGNORECASE,
)
_SPOKEN = re.compile(
    r"\b(?:на слух|слыш\w*|слуша\w*|устн\w*|рассказ\w*|говорит|говорят|подкаст\w*|"
    r"голосов\w*|аудио\w*|вслух|podcasts?|spoken|voice|audio|aloud|hear|listen\w*)\b",
    re.IGNORECASE,
)


def _supports_listening(text: str, quote: str) -> bool:
    # An acknowledgement alone does not say what the learner understands.
    if text.strip(" .!?…\n").casefold() in {"понимаю", "я понимаю", "i understand"}:
        return False
    # A short quote like “всё понятно” can omit the written medium.
    # Check the surrounding clause without reclassifying the learner's skill.
    start = text.index(quote)
    end = start + len(quote)
    for clause in re.finditer(r"[^.,!?;\n]+", text):
        if clause.end() <= start or clause.start() >= end:
            continue
        if _WRITTEN.search(clause.group()) and not _SPOKEN.search(clause.group()):
            return False
    return True
