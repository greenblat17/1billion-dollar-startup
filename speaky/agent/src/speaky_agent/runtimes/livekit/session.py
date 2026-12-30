import asyncio
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, Protocol

from livekit.agents import (
    NOT_GIVEN,
    Agent,
    AgentSession,
    APIConnectOptions,
    FunctionToolsExecutedEvent,
    SessionConnectOptions,
    llm,
)
from livekit.plugins.openai import LLM

from speaky_agent.domain.history import HistoryItem, invitation_topic
from speaky_agent.domain.profile import AskedTopic, NextStep, StudentContext
from speaky_agent.domain.turn import Batch, Start
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.services.onboarding import Onboarding

from .onboarding import (
    CONFIRMED,
    RECORDED,
    UNCONFIRMED,
    UNRECORDED,
    GoalTool,
    Outcome,
    instructions,
    reply_instructions,
    trial_offer_instructions,
)


class TextSession(Protocol):
    async def start(self, *, agent: Agent, record: bool) -> None: ...
    def on(
        self,
        event: Literal["function_tools_executed"],
        callback: Callable[[FunctionToolsExecutedEvent], None],
    ) -> object: ...


async def start(session: TextSession, agent: Agent) -> None:
    session.on("function_tools_executed", lambda event: event.cancel_tool_reply())
    await session.start(agent=agent, record=False)


def restored_chat(context: StudentContext) -> llm.ChatContext:
    chat = llm.ChatContext()
    for item in context.history:
        if isinstance(item, HistoryItem):
            chat.add_message(role=item.role, content=item.text)
            continue
        key = str(item.operation_id)
        if item.name == "save_goal":
            result = CONFIRMED if item.confirmed else UNCONFIRMED
        else:
            result = RECORDED if item.confirmed else UNRECORDED
        chat.items.extend(
            [
                llm.FunctionCall(
                    id=f"tool-call-{key}",
                    name=item.name,
                    call_id=item.call_id,
                    arguments=item.arguments,
                    extra={"operation_id": key},
                ),
                llm.FunctionCallOutput(
                    id=f"tool-result-{key}",
                    name=item.name,
                    call_id=item.call_id,
                    output=result,
                    is_error=False,
                ),
            ]
        )
    return chat


PAUSE_REPLIES = {
    "declined": "Хорошо, отложим. Можешь вернуться к этому, когда будет удобно.",
    "stopped": "Хорошо, остановимся здесь.",
}


class LiveKit:
    def __init__(
        self,
        provider: OpenRouter,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.now = now
        self.provider = provider

    async def generate(
        self, context: StudentContext, incoming: Start | Batch, onboarding: Onboarding
    ) -> list[str]:
        user = (
            "/start"
            if isinstance(incoming, Start)
            else "\n".join(m.text for m in incoming.messages)
        )
        applied = await onboarding.restore(context.profile.goal)
        tool = GoalTool(onboarding, user, context, self.now)
        # Acknowledging an explanation supplies no new profile facts.
        can_save = isinstance(incoming, Batch) and not tool.acknowledging
        if not can_save and tool.trial in PAUSE_REPLIES:
            await onboarding.guard(applied)
            return [PAUSE_REPLIES[tool.trial]]
        tools: list[llm.Tool | llm.Toolset] = (
            [tool.save_goal, tool.record_profile] if can_save else []
        )
        require_profile = can_save and tool.requires_profile_tool
        if require_profile:
            tools = [tool.record_profile]
        if can_save and tool.step == "schedule_trial":
            tools.append(tool.booking.schedule_trial_lesson)
        initial = instructions(tool, can_save=can_save)
        agent = Agent(instructions=initial, tools=tools)
        # The Agent constructor discards calls to tools no longer enabled.
        await agent.update_chat_ctx(
            restored_chat(context), exclude_invalid_function_calls=False
        )
        options = SessionConnectOptions(
            llm_conn_options=APIConnectOptions(
                max_retry=self.provider.retries, timeout=self.provider.timeout
            )
        )
        async with self.provider.client() as client:
            model = LLM.with_openrouter(
                model=self.provider.model,
                client=client,
                parallel_tool_calls=False,
                api_key=self.provider.key.get_secret_value(),
            )
            session = AgentSession[None](llm=model, conn_options=options)
            async with model, session:
                await start(session, agent)
                await onboarding.guard(applied)
                # A rejected quote permits only one forced, skills-only retry.
                while True:
                    handle = session.generate_reply(
                        user_input=user,
                        tool_choice={
                            "type": "function",
                            "function": {"name": "record_profile"},
                        }
                        if require_profile
                        else NOT_GIVEN,
                    )
                    try:
                        await handle
                    except asyncio.CancelledError:
                        onboarding.cancel_tool()
                        raise
                    if error := handle.exception():
                        raise error
                    if tool.outcome != Outcome.NEEDS_QUOTE:
                        break
                    if require_profile or client.finish_reason != "tool_calls":
                        raise RuntimeError("Invalid skill extraction")
                    tool.prepare_skill_retry()
                    require_profile = True
                    client.finish_reason = None
                    await agent.update_instructions(
                        "Повтори извлечение только навыков. Для каждого описания скопируй точные "
                        "слова из сообщения без перестановки и изменения окончаний. "
                        + initial
                    )
                    await agent.update_tools([tool.record_profile])
                    await agent.update_chat_ctx(
                        restored_chat(context), exclude_invalid_function_calls=False
                    )
                if tool.outcome == Outcome.FAILED or (
                    require_profile and tool.outcome == Outcome.UNUSED
                ):
                    return [
                        "Не удалось подтвердить сохранение данных. Давай попробуем ещё раз."
                    ]
                if tool.outcome != Outcome.UNUSED:
                    if client.finish_reason != "tool_calls":
                        raise RuntimeError("Incomplete tool call")
                    profile = await onboarding.current_profile(
                        require_goal=tool.require_goal
                    )
                    applied = await tool.apply(agent, profile)
                    await onboarding.guard(applied)
                    if (
                        tool.trial != context.trial
                        and tool.trial in PAUSE_REPLIES
                        and tool.action != "reply"
                    ):
                        return [PAUSE_REPLIES[tool.trial]]
                    client.finish_reason = None
                    handle = session.generate_reply(
                        instructions=reply_instructions(tool)
                    )
                    await handle
                    if error := handle.exception():
                        raise error
                choice = tool.booking.choice
                if choice is not None:
                    if (
                        client.finish_reason != "tool_calls"
                        or tool.step != "schedule_trial"
                        or not can_save
                    ):
                        raise RuntimeError("Invalid trial request")
                    if isinstance(choice, str):
                        return [choice]
                    return [await onboarding.schedule_trial(choice)]
                replies = _assistant_text(handle.chat_items, client.finish_reason)
                step = tool.step
                # A refusal of an activity during an existing pause needs no
                # elaboration. Keep tool decisions, questions and new requests.
                if step in PAUSE_REPLIES and re.fullmatch(
                    r"(?:я )?не (?:хочу|буду) (?:сейчас |пока )?"
                    r"(?:начинать|продолжать|обсуждать|выполнять|делать|рассказывать)"
                    r"\b[^,;.!?？\n]*[.!…]*",
                    user.strip(),
                    re.IGNORECASE,
                ):
                    return ["Хорошо, не будем."]
                if tool.action == "offer_trial" and _revise_offer(replies, tool):
                    # The draft is not a receipt. Rewrite once with no tools,
                    # before trimming could separate an example from its context.
                    await agent.update_tools([])
                    client.finish_reason = None
                    handle = session.generate_reply(
                        instructions=(
                            "Rewrite the draft in plain text without quoting questions. "
                            "Keep the concrete detail and the learner's current level. "
                            + trial_offer_instructions(tool.profile)
                        ),
                        tool_choice="none",
                    )
                    await handle
                    if error := handle.exception():
                        raise error
                    replies = _assistant_text(handle.chat_items, client.finish_reason)
                    if _mixed_questions(replies):
                        return [
                            "Не получилось сформулировать ответ. Давай попробуем ещё раз."
                        ]
                text, topic = prepare_reply(
                    replies,
                    "support" if tool.action in ("support", "wording") else step,
                    answer_only=tool.action == "reply",
                )
                if (
                    step == "declined"
                    and tool.action == "reply"
                    and re.search(r"\b(?:пробн\w*|урок\w*|trial|lesson)\b", text, re.I)
                ):
                    return [PAUSE_REPLIES["declined"]]
                if topic is not None:
                    await onboarding.asked((topic,))
                return [text]


def _assistant_text(items: list[llm.ChatItem], finish_reason: str | None) -> list[str]:
    if finish_reason != "stop":
        raise RuntimeError("Model did not confirm a complete response")
    return [
        item.text_content
        for item in items
        if item.type == "message"
        and item.role == "assistant"
        and item.text_content
        and not item.interrupted
    ]


def _revise_offer(replies: list[str], tool: GoalTool) -> bool:
    if _mixed_questions(replies):
        return True
    level = tool.profile.self_reported_cefr
    if not level or level == "from_scratch":
        return False
    text = "\n".join(replies).strip()
    return (
        invitation_topic(text) is not None
        and bool(re.search(r"[.!]\s+\S", text))
        and not re.search(rf"\b{level}\b", text, re.I)
    )


def _mixed_questions(replies: list[str]) -> bool:
    text = "\n".join(replies).replace("？", "?")
    return text.count("?") > 1 and any(mark in text for mark in '«“"*')


def _plain_example(match: re.Match[str]) -> str:
    content = match[1]
    if (
        "?" in content
        and re.search(r":\s*(?:[-*•]\s+)?$", match.string[: match.start()])
        and not any(mark in content for mark in '«“"')
    ):
        return f"«{content}»"
    return content


_QUOTED = re.compile(r'«[^«»\n]+»|“[^“”\n]+”|"[^"\n]+"')


def _comparison(text: str) -> str | None:
    # Preserve labelled examples only when every question is inside a
    # quotation. A follow-up addressed to the learner still needs trimming.
    labelled = 0
    lines: list[str] = []
    for line in text.splitlines():
        line = re.sub(r"\*([^*\n]+)\*", r"«\1»", line)
        if "?" in line:
            if "?" in _QUOTED.sub("", line):
                return None
            # A label can precede a quote inline or follow it after a dash.
            for quote in _QUOTED.finditer(line):
                if "?" not in quote.group():
                    continue
                prefix = line[: quote.start()].rstrip()
                suffix = line[quote.end() :].lstrip()
                if prefix.endswith(":") or re.match(r"[—–-]\s+\w", suffix):
                    labelled += 1
        lines.append(line)
    return "\n".join(lines) if labelled >= 2 else None


def prepare_reply(
    replies: list[str], step: NextStep | Literal["support"], *, answer_only: bool
) -> tuple[str, AskedTopic | None]:
    # The receipt covers the actual question and its context in one message.
    text = "\n".join(replies).strip().replace("？", "?")
    if not text:
        raise RuntimeError("Missing onboarding reply")
    # Providers can serialize a tool call as ordinary text with finish_reason=stop.
    if re.search(r"</?(?:[｜|]DSML[｜|]|tool_calls?\b)", text, re.IGNORECASE):
        return "Не получилось сформулировать ответ. Давай попробуем ещё раз.", None
    # Telegram displays plain text. Remove paired emphasis before trimming.
    text = re.sub(r"\*\*([^*]+)\*\*", _plain_example, text)
    before, question, after = text.partition("?")
    if step == "support":
        # A question here offers help with wording. It must not create
        # a profile or trial receipt, even when an offer was due.
        if re.search(r"\b(?:пробн\w*|урок\w*|trial|lesson)\b", text, re.I):
            return "Очень жаль. Помочь подобрать слова?", None
        if question and not re.search(
            r"\b(?:помо(?:гу|чь)|подобрать|написать|сформулировать|сказать|help|write|words)\b",
            before,
            re.I,
        ):
            return "Очень жаль.", None
        return text if not after else before + question, None
    if step == "schedule_trial":
        if not question:
            return "Когда удобно встретиться и в каком часовом поясе?", None
        return before + question, None
    if not question:
        return text, None
    if answer_only and step not in PAUSE_REPLIES and "?" in after:
        if comparison := _comparison(text):
            return comparison, None
    # A quoted question can be followed by more sentences inside the
    # example. Stop at its closing delimiter, not the first question mark.
    for span in re.finditer(r'«[^«»]+»|“[^“”]+”|"[^"]+"', text):
        if span.start() < len(before) < span.end():
            if span.group().count("?") > 1:
                return before + question + span.group()[-1], None
            if text.count("?") == 1:
                return text, None
            # Keep a complete translation before a separate follow-up question.
            translation = re.match(
                r'\s*[—–-]?\s*(?:«[^«»?]+»|“[^“”?]+”|"[^"?]+")[.!]?',
                text[span.end() :],
            )
            return text[: span.end()] + (translation[0] if translation else ""), None
    if answer_only or step in ("declined", "stopped", "offered"):
        end = max(before.rfind(mark) for mark in ".!\n")
        if end >= 0 and (answer := before[: end + 1].strip()):
            return answer, None
        return "Можем вернуться к этому позже.", None
    if step == "offer_trial" and "?" in after:
        # Keep a concrete proposal, but never turn two unrelated questions
        # into a trial invitation or count an answer to a profile question.
        if topic := invitation_topic(after.strip()):
            if plan := re.fullmatch(r"(.+[.!])\s+[^.!?]+", before, re.DOTALL):
                return plan[1] + "\n" + after.strip(), topic
            if re.match(
                r"(?:Можем (?:вместе )?разобрать(?:ся)?|Разбер[её]м(?:ся)?(?: вместе)?), как ",
                before,
                re.I,
            ):
                return before.rstrip() + ".\n" + after.strip(), topic
            return after.strip(), topic
    text = before + question
    if isinstance(step, tuple):
        return text, step[0]
    if step == "offer_trial":
        return text, invitation_topic(text)
    return text, None
