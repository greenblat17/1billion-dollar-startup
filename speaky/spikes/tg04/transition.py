# /// script
# requires-python = "==3.12.10"
# dependencies = [
#     "livekit-agents==1.9.7",
#     "livekit-plugins-openai==1.9.7",
#     "openai==3.76.1",
#     "httpx2==2.18.2",
#     "psycopg[binary]==3.3.11",
# ]
# ///

import argparse
import asyncio
import json
import os
import platform
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import NamedTuple
from unittest.mock import Mock
from uuid import uuid4

import httpx2
from livekit.agents import (
    Agent,
    AgentSession,
    APIConnectOptions,
    RunContext,
    SessionConnectOptions,
    ToolError,
    function_tool,
    llm,
)
from livekit.plugins.openai import LLM
from openai import AsyncOpenAI
from psycopg import AsyncConnection, sql

MODEL = "openai/gpt-4.1-mini"
URL = "https://openrouter.ai/api/v1"
INPUT = "My marker is IRIS_41. Continue."
ANSWER = "READY IRIS_41"


class State(NamedTuple):
    stage: str
    version: int


A, B = State("A", 1), State("B", 2)


class Config(NamedTuple):
    instructions: str
    tool: llm.FunctionTool


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def log(**fields) -> None:
    print(json.dumps(fields, ensure_ascii=False), flush=True)


@asynccontextmanager
async def dialogue():
    schema = "tg04_" + uuid4().hex
    name = sql.Identifier(schema)
    async with await AsyncConnection.connect(
        os.environ["DATABASE_URL"], autocommit=True
    ) as db:
        await db.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        try:
            await db.execute(sql.SQL("SET search_path TO {}").format(name))
            await db.execute("""
                CREATE TABLE workflow (
                    singleton bool PRIMARY KEY CHECK (singleton),
                    stage text NOT NULL, version int NOT NULL, prompt text NOT NULL
                );
                CREATE TABLE events (id text PRIMARY KEY, result text NOT NULL);
                CREATE TABLE effects (event_id text PRIMARY KEY REFERENCES events)
            """)
            await db.execute("INSERT INTO workflow VALUES (true, 'A', 1, %s)", (INPUT,))
            yield db, schema
        finally:
            await db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))


async def state(db: AsyncConnection) -> State:
    row = await (await db.execute("SELECT stage, version FROM workflow")).fetchone()
    if not row:
        raise RuntimeError("Missing workflow")
    return State(*row)


async def snapshot(db: AsyncConnection) -> dict:
    events = await (await db.execute("SELECT id, result FROM events")).fetchall()
    effects = await (await db.execute("SELECT event_id FROM effects")).fetchall()
    return dict(
        state=await state(db), events=events, effects=[row[0] for row in effects]
    )


class Stale(Exception):
    pass


class InterruptedBeforeApply(Exception):
    pass


class MissingConfig(Exception):
    pass


class Runtime:
    def __init__(self, db: AsyncConnection, schema: str, case: str):
        self.db = db
        self.schema = schema
        self.case = case
        self.barrier = asyncio.Barrier(2) if case == "race" else None
        self.applied: State | None = None
        self.agent = Agent(instructions="")
        self.configs = {
            A: Config("Call advance exactly once. Do not output text.", self.advance),
            B: Config(
                "After advance succeeds, reply only with READY followed by a space "
                "and the user's marker. Do not call tools.",
                self.status,
            ),
        }
        self.outcomes: dict[str, str] = {}
        self.conflicts: dict[str, State] = {}

    async def apply(self, history: llm.ChatContext) -> None:
        self.applied = None
        current = await state(self.db)
        if current not in self.configs:
            raise MissingConfig(f"Cannot restore configuration for {current}")
        config = self.configs[current]
        await self.agent.update_instructions(config.instructions)
        await self.agent.update_tools([config.tool])
        await self.agent.update_chat_ctx(history, exclude_invalid_function_calls=False)
        require(
            self.agent.instructions == config.instructions, "instruction update failed"
        )
        require(self.agent.tools == [config.tool], "tool update failed")
        self.applied = current
        log(applied=current, tool=config.tool.id)

    async def guard(self, expected: State) -> None:
        current = await state(self.db)
        if self.applied != current or current != expected:
            raise Stale(
                f"expected={expected} applied={self.applied} persisted={current}"
            )

    @function_tool
    async def status(self) -> str:
        """Check the current stage."""
        await self.guard(B)
        return B.stage

    @function_tool
    async def advance(self, context: RunContext) -> str:
        """Move from A to B once."""
        event = context.function_call.call_id
        async with await AsyncConnection.connect(
            os.environ["DATABASE_URL"], options=f"-c search_path={self.schema}"
        ) as tx:
            current = await state(tx)
            while True:
                saved = await (
                    await tx.execute(
                        "SELECT result FROM events WHERE id = %s", (event,)
                    )
                ).fetchone()
                if saved:
                    self.outcomes[event] = "replay"
                    return saved[0]
                if current != A or current != self.applied:
                    self.outcomes[event] = "denied"
                    raise ToolError(
                        f"advance denied: applied={self.applied} persisted={current}"
                    )
                if self.barrier:
                    log(
                        event=event,
                        before_barrier=current,
                        expected=A,
                        backend=tx.info.backend_pid,
                    )
                    await self.barrier.wait()
                changed = await tx.execute(
                    "UPDATE workflow SET stage='B', version=version+1 WHERE stage='A' AND version=%s",
                    (A.version,),
                )
                if changed.rowcount:
                    break
                current = await state(tx)
                self.conflicts[event] = current
                log(conflict=event, expected=A, reread=current)
            if self.case == "rollback":
                self.outcomes[event] = "rollback"
                raise ToolError("Injected failure after UPDATE before INSERT")
            result = f"Advanced to B: {event}"
            await tx.execute("INSERT INTO events VALUES (%s, %s)", (event, result))
            await tx.execute("INSERT INTO effects VALUES (%s)", (event,))
        self.outcomes[event] = "committed"
        return result

    async def generate(self, session: AgentSession, expected: State) -> llm.ChatContext:
        await self.guard(expected)
        if expected == A:
            await session.generate_reply(user_input=INPUT)
        else:
            await session.generate_reply()
        history = self.agent.chat_ctx.copy(
            exclude_instructions=True, exclude_config_update=True
        )
        log(transcript=history.to_dict(exclude_metrics=True))
        return history


def controlled(request: httpx2.Request) -> httpx2.Response:
    body = json.loads(request.content)
    if body["tools"][0]["function"]["name"] == "advance":
        calls = [
            {
                "index": i,
                "id": f"call_{i}",
                "type": "function",
                "function": {"name": "advance", "arguments": "{}"},
            }
            for i in range(2 if body["parallel_tool_calls"] else 1)
        ]
        delta, finish = {"tool_calls": calls}, "tool_calls"
    else:
        delta, finish = {"content": ANSWER}, "stop"
    chunk = {
        "id": "tg04",
        "created": 1,
        "model": MODEL,
        "object": "chat.completion.chunk",
        "choices": [
            {
                "index": 0,
                "delta": {"role": "assistant", **delta},
                "finish_reason": finish,
            }
        ],
    }
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
    )


@asynccontextmanager
async def start(runtime: Runtime, requests: list[dict]):
    live = runtime.case == "live"
    key = os.environ["OPENROUTER_API_KEY"] if live else "controlled"

    async def observe(request: httpx2.Request) -> None:
        body = json.loads(await request.aread())
        current = await state(runtime.db)
        sent = dict(
            persisted=current,
            applied=runtime.applied,
            model=body["model"],
            tools=[t["function"]["name"] for t in body["tools"]],
            messages=body["messages"],
        )
        log(request=sent)
        requests.append(sent)
        config = runtime.configs[current]
        require(
            current == runtime.applied and body["model"] == MODEL, "stale generation"
        )
        require(sent["tools"] == [config.tool.id], "wrong tool set")
        require(
            body["messages"][0]["content"] == config.instructions, "wrong instructions"
        )

    http = httpx2.AsyncClient(
        transport=None if live else httpx2.MockTransport(controlled),
        event_hooks={"request": [observe]},
    )
    client = AsyncOpenAI(api_key=key, base_url=URL, max_retries=0, http_client=http)
    model = LLM.with_openrouter(
        model=MODEL,
        client=client,
        api_key=key,
        temperature=0,
        parallel_tool_calls=bool(runtime.barrier),
    )
    options = SessionConnectOptions(
        llm_conn_options=APIConnectOptions(max_retry=0, timeout=30)
    )
    session = AgentSession(llm=model, conn_options=options)
    session.on("function_tools_executed", lambda event: event.cancel_tool_reply())
    async with client, model, session:
        await session.start(agent=runtime.agent, record=False)
        yield session


async def check_old_tool(
    runtime: Runtime, before: dict, event: str, *, replay: bool
) -> None:
    call = llm.FunctionCall(name="advance", call_id=event, arguments="{}")
    try:
        output = await runtime.configs[A].tool(
            Mock(spec=RunContext, function_call=call)
        )
    except ToolError as error:
        if replay:
            raise
        output = str(error)
    else:
        require(replay, "stale tool allowed")
        require(output == before["events"][0][1], "replay lost the original result")
    after = await snapshot(runtime.db)
    log(
        event=event,
        outcome=runtime.outcomes[event],
        output=output,
        before=before,
        after=after,
    )
    expected = "replay" if replay else "denied"
    require(runtime.outcomes[event] == expected, "unexpected tool outcome")
    require(before == after, "duplicate side effect")


async def reply(
    runtime: Runtime, session: AgentSession, requests: list[dict], committed: dict
):
    history = await runtime.generate(session, B)
    require([r["applied"] for r in requests] == [A, B], "unexpected generation count")
    messages = requests[1]["messages"]
    event, result = committed["events"][0]
    calls = [
        (c["id"], c["function"]["name"])
        for m in messages
        for c in m.get("tool_calls", [])
    ]
    outputs = [
        (m["tool_call_id"], m["content"]) for m in messages if m["role"] == "tool"
    ]
    require(
        [m["content"] for m in messages if m["role"] == "user"] == [INPUT],
        "lost user input",
    )
    require(
        (event, "advance") in calls and (event, result) in outputs, "lost tool pair"
    )
    last = history.items[-1]
    require(
        last.type == "message"
        and last.role == "assistant"
        and last.text_content == ANSWER,
        "unexpected reply",
    )


async def run(
    case: str, db: AsyncConnection, schema: str, requests: list[dict]
) -> None:
    runtime = Runtime(db, schema, case)
    initial = await snapshot(db)
    log(case=case, initial=initial)
    async with start(runtime, requests) as session:
        await runtime.apply(llm.ChatContext.empty())
        history = await runtime.generate(session, A)
        committed = await snapshot(db)
        log(outcomes=runtime.outcomes, snapshot=committed)
        require(len(requests) == 1, "unexpected tool follow-up")
        if case == "rollback":
            require(
                runtime.outcomes == {"call_0": "rollback"} and committed == initial,
                "rollback failed",
            )
            return
        expected = ["committed", "denied"] if case == "race" else ["committed"]
        require(
            sorted(runtime.outcomes.values()) == expected, "wrong transition outcomes"
        )
        [(event, result)] = committed["events"]
        require(
            committed["state"] == B
            and committed["effects"] == [event]
            and runtime.outcomes[event] == "committed",
            "bad commit",
        )
        successful = [
            (item.call_id, item.output)
            for item in history.items
            if item.type == "function_call_output" and not item.is_error
        ]
        require(successful == [(event, result)], "stored result differs from LiveKit")
        if case == "race":
            [loser] = [
                key for key, outcome in runtime.outcomes.items() if outcome == "denied"
            ]
            require(
                runtime.conflicts == {loser: B}, "loser did not reread B after conflict"
            )

        if case in {"recover", "stop"}:
            await check_old_tool(runtime, committed, "gap", replay=False)
            try:
                await runtime.generate(session, A)
            except Stale as error:
                log(blocked=str(error))
            else:
                raise RuntimeError("stale generation")
            raise InterruptedBeforeApply(
                f"committed={committed['state']} applied={runtime.applied}"
            )
        await runtime.apply(history)
        if case == "replay":
            await check_old_tool(runtime, committed, event, replay=True)
            await check_old_tool(runtime, committed, "stale", replay=False)
        await reply(runtime, session, requests, committed)
        require(await snapshot(db) == committed, "unexpected write")


async def restart(
    case: str, db: AsyncConnection, schema: str, requests: list[dict]
) -> None:
    committed = await snapshot(db)
    runtime = Runtime(db, schema, case)
    async with start(runtime, requests) as session:
        prompt, event, result = await (
            await db.execute(
                "SELECT prompt, id, result FROM workflow CROSS JOIN events"
            )
        ).fetchone()
        history = llm.ChatContext.empty()
        history.add_message(role="user", content=prompt)
        history.insert(llm.FunctionCall(name="advance", call_id=event, arguments="{}"))
        history.insert(
            llm.FunctionCallOutput(
                name="advance", call_id=event, output=result, is_error=False
            )
        )
        if case == "stop":
            del runtime.configs[B]
        try:
            await runtime.apply(history)
        except MissingConfig as error:
            if case != "stop":
                raise
            log(stopped=str(error), applied=runtime.applied)
            require(runtime.applied is None and len(requests) == 1, "unsafe recovery")
        else:
            require(case == "recover", "fault did not stop execution")
            await reply(runtime, session, requests, committed)
        require(await snapshot(db) == committed, "recovery changed state")


async def main(live: bool) -> None:
    log(
        python=platform.python_version(),
        model=MODEL,
        endpoint=URL if live else "MockTransport",
        packages={
            p: version(p)
            for p in (
                "livekit-agents",
                "livekit-plugins-openai",
                "openai",
                "httpx2",
                "psycopg",
            )
        },
    )
    for case in ["live"] if live else ["rollback", "replay", "recover", "stop", "race"]:
        async with dialogue() as (db, schema):
            requests = []
            try:
                await run(case, db, schema, requests)
            except InterruptedBeforeApply as error:
                log(fault=str(error))
                await restart(case, db, schema, requests)
            final = await snapshot(db)
            stages = [request["applied"] for request in requests]
            require(
                stages == ([A] if case in {"rollback", "stop"} else [A, B]),
                "unexpected generations",
            )
            log(
                passed=case,
                postgres=db.info.server_version,
                final=final,
                generations={"A": stages.count(A), "B": stages.count(B)},
                effects=len(final["effects"]),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if not os.environ.get("DATABASE_URL"):
        raise SystemExit("Set DATABASE_URL")
    if args.live and not os.environ.get("OPENROUTER_API_KEY"):
        raise SystemExit("Set OPENROUTER_API_KEY")
    asyncio.run(asyncio.wait_for(main(args.live), timeout=120))
