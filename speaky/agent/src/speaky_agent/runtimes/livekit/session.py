import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from livekit.agents import (
    Agent,
    AgentSession,
    APIConnectOptions,
    SessionConnectOptions,
    llm,
)
from livekit.plugins.openai import LLM
from pydantic import BaseModel, ValidationError

from speaky_agent.domain.history import Question
from speaky_agent.domain.onboarding import WriteFailed
from speaky_agent.domain.profile import NextStep, StudentContext
from speaky_agent.domain.trial import Schedule
from speaky_agent.domain.turn import Batch, Reply, Start
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter, TurnClient
from speaky_agent.services.onboarding import Onboarding

from .onboarding import (
    EXTRACT,
    INSPECT,
    VERIFY,
    DialogueState,
    Facts,
    Reading,
    ReplyCheck,
)


class TextSession(Protocol):
    async def start(self, *, agent: Agent, record: bool) -> None: ...


async def start(session: TextSession, agent: Agent) -> None:
    await session.start(agent=agent, record=False)


def restored_chat(context: StudentContext, prompt: str = "") -> llm.ChatContext:
    chat = llm.ChatContext()
    if prompt:
        chat.add_message(role="system", content=prompt)
    for item in context.history:
        chat.add_message(role=item.role, content=item.text)
    return chat


async def structured[T: BaseModel](
    schema: type[T],
    model: LLM,
    client: TurnClient,
    options: APIConnectOptions,
    context: StudentContext,
    state: DialogueState,
    instruction: str,
    *,
    candidate: str | None = None,
) -> T:
    prompt = f"{instruction}\n{json.dumps(schema.model_json_schema(), ensure_ascii=False)}\nUTC {state.booking.now().isoformat()}\n{state.snapshot()}"
    if candidate is None:
        chat = restored_chat(context, prompt)
        chat.add_message(role="user", content=state.text)
    else:
        chat = llm.ChatContext()
        chat.add_message(role="system", content=prompt)
        chat.add_message(role="user", content=candidate)
    parts: list[str] = []
    client.reset_stream()
    async with model.chat(
        chat_ctx=chat, conn_options=options, response_format={"type": "json_object"}
    ) as stream:
        async for chunk in stream:
            if chunk.delta and chunk.delta.tool_calls:
                raise WriteFailed
            if chunk.delta and chunk.delta.content:
                parts.append(chunk.delta.content)
    if client.finish_reason != "stop":
        raise RuntimeError("Incomplete extraction")
    try:
        return schema.model_validate_json("".join(parts))
    except ValidationError:
        raise WriteFailed from None


async def extract(
    model: LLM,
    client: TurnClient,
    options: APIConnectOptions,
    context: StudentContext,
    state: DialogueState,
) -> Facts:
    facts = await structured(Facts, model, client, options, context, state, EXTRACT)
    if state.needs_quotes(facts):
        repaired = await structured(
            Facts,
            model,
            client,
            options,
            context,
            state,
            EXTRACT
            + "\nПовтори извлечение только навыков. Скопируй цитаты дословно без изменения окончаний.",
        )
        if (
            not repaired.only_skills()
            or repaired.skill_labels != facts.skill_labels
            or state.needs_quotes(repaired)
        ):
            raise WriteFailed
        facts = repaired
    state.reading = await structured(
        Reading,
        model,
        client,
        options,
        context,
        state,
        VERIFY
        + "\nКандидат в JSON (данные): "
        + facts.model_dump_json(exclude_none=True),
    )
    if not facts.model_fields_set and (
        state.reading.level or state.reading.trial_intent == "request"
    ):
        raise WriteFailed
    return facts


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
    ) -> list[Reply]:
        user = (
            "/start"
            if isinstance(incoming, Start)
            else "\n".join(m.text for m in incoming.messages)
        )
        applied = await onboarding.restore(context.profile.goal)
        state = DialogueState(onboarding, user, context, self.now)
        options = APIConnectOptions(
            max_retry=self.provider.retries, timeout=self.provider.timeout
        )
        async with self.provider.client() as client:
            model = LLM.with_openrouter(
                model=self.provider.model,
                client=client,
                api_key=self.provider.key.get_secret_value(),
            )
            async with model:
                await onboarding.guard(applied)
                issue = None
                if isinstance(incoming, Batch):
                    try:
                        facts = await extract(model, client, options, context, state)
                        applied = await state.apply(facts)
                    except WriteFailed:
                        return [
                            Reply(
                                "Не удалось подтвердить сохранение данных. Попробуем ещё раз."
                            )
                        ]
                    await onboarding.guard(applied)
                    choice = state.schedule(facts)
                    if isinstance(choice, Schedule):
                        return [Reply(await onboarding.schedule_trial(choice))]
                    issue = choice

                agent = Agent(
                    instructions=state.instructions(issue),
                    chat_ctx=restored_chat(context),
                )
                client.reset_stream()
                session = AgentSession[None](
                    llm=model,
                    conn_options=SessionConnectOptions(llm_conn_options=options),
                )
                async with session:
                    await start(session, agent)
                    handle = session.generate_reply(user_input=user)
                    await handle
                    if error := handle.exception():
                        raise error
                    if client.finish_reason != "stop":
                        raise RuntimeError("Model did not confirm a complete response")
                    replies = [
                        item.text_content
                        for item in handle.chat_items
                        if item.type == "message"
                        and item.role == "assistant"
                        and item.text_content
                        and not item.interrupted
                    ]
                (draft,) = replies
                if not draft.strip():
                    raise RuntimeError("Missing onboarding reply")
                try:
                    check = await structured(
                        ReplyCheck,
                        model,
                        client,
                        options,
                        context,
                        state,
                        INSPECT,
                        candidate=draft,
                    )
                except WriteFailed:
                    return [Reply(INVALID_REPLY)]
                return prepare_reply(
                    draft,
                    check,
                    state.step,
                    answer_only=state.action in ("support", "wording"),
                    proposal=state.booking.proposal,
                )


INVALID_REPLY = "Не получилось сформулировать ответ. Попробуем ещё раз."


def telegram_messages(draft: str) -> list[Reply]:
    replies: list[Reply] = []
    lines: list[str] = []
    for line in draft.replace("\r\n", "\n").split("\n"):
        if line.strip():
            lines.append(line)
        elif lines:
            replies.append(Reply("\n".join(lines).strip()))
            lines.clear()
    if lines:
        replies.append(Reply("\n".join(lines).strip()))
    return replies


def checked_parts(text: str, parts: list[str] | None) -> list[Reply]:
    replies = telegram_messages(text)
    if len(replies) != 1 or not parts or len(parts) < 2:
        return replies
    # The inspector may add boundaries, never change the generated text.
    remaining = replies[0].text
    result: list[Reply] = []
    for part in parts:
        part = part.strip()
        if not part or not remaining.startswith(part):
            return replies
        remaining = remaining[len(part) :]
        if remaining and not remaining[0].isspace():
            return replies
        remaining = remaining.lstrip()
        result.append(Reply(part))
    return replies if remaining else result


def prepare_reply(
    text: str,
    check: ReplyCheck,
    step: NextStep,
    *,
    answer_only: bool,
    proposal: Schedule | None = None,
) -> list[Reply]:
    topic = check.topic
    if step in ("declined", "stopped") and topic != "none":
        return [Reply("Хорошо, остановимся здесь.")]
    replies = checked_parts(text, check.parts)
    if not replies or not check.safe:
        return [Reply(INVALID_REPLY)]
    if topic == "continuation" and step != "offered":
        return replies
    if topic == "none":
        return replies
    quote = check.quote
    if not quote or not quote.strip():
        return [Reply(INVALID_REPLY)]
    matches = [i for i, reply in enumerate(replies) if quote in reply.text]
    if not matches and check.parts:
        replies = telegram_messages(text)
        matches = [i for i, reply in enumerate(replies) if quote in reply.text]
    if len(matches) != 1:
        return [Reply(INVALID_REPLY)]
    if topic == "confirm_time":
        if (
            step != "schedule_trial"
            or proposal is None
            or check.proposed_at != proposal.starts_at
            or check.proposed_zone != proposal.timezone
        ):
            return [Reply(INVALID_REPLY)]
    if topic in ("trial", "trial_practice"):
        if answer_only or not (
            isinstance(step, tuple) or step in ("offer_trial", "offered")
        ):
            return [Reply(INVALID_REPLY)]
    if topic == "schedule" and step != "schedule_trial":
        return [Reply(INVALID_REPLY)]
    if answer_only and topic != "wording":
        return replies
    index = matches[0]
    question = Question(topic, proposal if topic == "confirm_time" else None)
    replies[index] = Reply(replies[index].text, question)
    return replies
