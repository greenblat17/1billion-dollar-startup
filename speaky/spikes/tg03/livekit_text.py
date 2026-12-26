# /// script
# requires-python = "==3.12.10"
# dependencies = [
#     "livekit-agents==1.9.7",
#     "livekit-plugins-openai==1.9.7",
#     "openai==3.76.1",
#     "httpx2==2.18.2",
# ]
# ///
"""TG-03. Run with uv run --script livekit_text.py and OPENROUTER_API_KEY."""

import asyncio
import json
import os
import platform
import secrets
from dataclasses import dataclass
from importlib.metadata import version

import httpx2
from livekit.agents import (
    APIConnectionError,
    APIConnectOptions,
    Agent,
    AgentSession,
    SessionConnectOptions,
    ToolError,
    function_tool,
    llm,
)
from livekit.plugins.openai import LLM
from openai import AsyncOpenAI

MODEL = "openai/gpt-4.1-mini"
URL = "https://openrouter.ai/api/v1"
FIRST = (
    "Call issue once, wait for its result, then call redeem once with the exact code "
    "returned by issue. After redeem succeeds, reply only with OPEN followed by a "
    "space and the user's marker. Never include the code or receipt in your reply."
)
NEXT = (
    "Call verify once with the exact receipt returned by redeem in the previous turn. "
    "After success reply only with CHECKED followed by a space and the verify result."
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


@dataclass
class Scenario:
    marker: str
    code: str | None = None
    receipt: str | None = None

    def agent(self, resume: bool) -> Agent:
        @function_tool
        async def issue() -> str:
            """Issue a one-time code."""
            self.code = secrets.token_hex(5)
            return self.code

        @function_tool
        async def redeem(code: str) -> str:
            """Exchange the issued code for a receipt."""
            if code != self.code:
                raise ToolError("Invalid code")
            self.receipt = secrets.token_hex(6)
            return self.receipt

        @function_tool
        async def verify(receipt: str) -> str:
            """Verify the previous turn's receipt and return the marker."""
            if receipt != self.receipt:
                raise ToolError("Invalid receipt")
            return self.marker

        if resume:
            return Agent(instructions=NEXT, tools=[verify])
        return Agent(instructions=FIRST, tools=[issue, redeem])


async def turn(
    state: Scenario,
    history: str | None = None,
    *,
    barrier: asyncio.Barrier | None = None,
    fail: bool = False,
) -> str:
    resume = history is not None
    agent = state.agent(resume)
    previous = llm.ChatContext.empty()
    if history is not None:
        previous = llm.ChatContext.from_dict(json.loads(history))
        # Agent's constructor otherwise drops calls for tools absent in this turn.
        await agent.update_chat_ctx(previous, exclude_invalid_function_calls=False)

    requests = []
    errors = []
    closed = []

    async def observe(request: httpx2.Request) -> None:
        body = json.loads(await request.aread())
        requests.append(
            {
                "model": body["model"],
                "tools": [tool["function"]["name"] for tool in body["tools"]],
                "messages": body["messages"],
            }
        )
        if barrier and len(requests) == 1:
            await barrier.wait()
        if fail:
            raise httpx2.ConnectError("TG-03 injected outage", request=request)

    http = httpx2.AsyncClient(event_hooks={"request": [observe]})
    client = AsyncOpenAI(
        api_key=os.environ["OPENROUTER_API_KEY"],
        base_url=URL,
        max_retries=0 if fail else 4,
        http_client=http,
    )
    model = LLM.with_openrouter(
        model=MODEL, client=client, temperature=0, parallel_tool_calls=False
    )
    options = SessionConnectOptions(llm_conn_options=APIConnectOptions(max_retry=0, timeout=30))
    session = AgentSession(llm=model, conn_options=options)
    session.on("close", lambda event: closed.append(event.reason.value))
    session.on("error", lambda event: errors.append(type(event.error.error).__name__))
    user = "Check my previous receipt." if resume else f"My marker is {state.marker}"
    async with client, model, session:
        await session.start(agent=agent, record=False)
        try:
            await session.run(user_input=user)
        except APIConnectionError as exc:
            if not fail or "TG-03 injected outage" not in str(exc):
                raise
            errors.append(str(exc))
        context = agent.chat_ctx.copy(exclude_instructions=True, exclude_config_update=True)
        saved = json.dumps(context.to_dict(exclude_metrics=True))
    print(
        json.dumps(
            {
                "marker": state.marker,
                "phase": "failure" if fail else "resume" if resume else "first",
                "requests": requests,
                "history": json.loads(saved),
                "errors": errors,
                "session_close": closed,
                "client_closed": client.is_closed(),
                "http_closed": http.is_closed,
            }
        ),
        flush=True,
    )
    require(len(closed) == 1 and client.is_closed() and http.is_closed, "resource leak")
    if fail:
        require(len(requests) == 1 and bool(errors), "injected outage was not observed")
        return saved

    require(not errors and requests, "LLM request failed")
    names = ["verify"] if resume else ["issue", "redeem"]
    for request in requests:
        require(request["model"] == MODEL and sorted(request["tools"]) == names, "configuration")
        require(request["messages"][0]["content"] == agent.instructions, "instructions")
    if resume:
        messages = requests[0]["messages"]
        sent = [
            (call["id"], call["function"]["name"], json.loads(call["function"]["arguments"]))
            for message in messages
            for call in message.get("tool_calls", [])
        ]
        outputs = [(m["tool_call_id"], m["content"]) for m in messages if m["role"] == "tool"]
        require(
            sent
            == [
                (i.call_id, i.name, json.loads(i.arguments))
                for i in previous.items
                if i.type == "function_call"
            ],
            "missing restored calls",
        )
        require(
            outputs
            == [(i.call_id, i.output) for i in previous.items if i.type == "function_call_output"],
            "missing restored results",
        )
    restored = llm.ChatContext.from_dict(json.loads(saved))
    require(context.is_equivalent(restored), "JSON roundtrip changed history")
    offset = len(previous.items)
    require(previous.is_equivalent(llm.ChatContext(context.items[:offset])), "history lost")
    items = context.items[offset:]
    require(items[0].type == "message" and items[0].role == "user", "missing input")
    calls = [item for item in items if item.type in {"function_call", "function_call_output"}]
    require(len(calls) == 2 * len(names), "unexpected number of calls or results")
    for index, name in enumerate(names):
        call, result = calls[2 * index : 2 * index + 2]
        require(
            call.type == "function_call"
            and result.type == "function_call_output"
            and call.name == result.name == name
            and call.call_id == result.call_id
            and not result.is_error,
            f"missing successful pair for {name}",
        )
    final = items[-1]
    expected = ("CHECKED " if resume else "OPEN ") + state.marker
    require(
        final.type == "message" and final.role == "assistant" and final.text_content == expected,
        "unexpected final response",
    )
    return saved


async def main() -> None:
    print(
        json.dumps(
            {
                "python": platform.python_version(),
                "packages": {
                    p: version(p)
                    for p in ("livekit-agents", "livekit-plugins-openai", "openai", "httpx2")
                },
                "endpoint": URL,
                "model": MODEL,
            }
        ),
        flush=True,
    )
    baseline = asyncio.all_tasks()

    async def check_tasks(phase: str) -> None:
        pending = asyncio.all_tasks() - baseline
        if pending:
            await asyncio.wait(pending, timeout=2)
        leaked = sorted(t.get_name() for t in asyncio.all_tasks() - baseline)
        print(json.dumps({"after": phase, "pending_tasks": leaked}), flush=True)
        require(not leaked, "pending asyncio tasks")

    a, b = Scenario("IRIS_41"), Scenario("LIME_72")
    barrier = asyncio.Barrier(2)
    first, other = await asyncio.gather(turn(a, barrier=barrier), turn(b, barrier=barrier))
    require(a.marker not in other and b.marker not in first, "cross-student history")
    await check_tasks("concurrent")
    resumed = await turn(a, first)
    require(b.marker not in resumed, "cross-student restored history")
    await check_tasks("resumed")
    await turn(Scenario("OUTAGE_93"), fail=True)
    await check_tasks("failure")
    print(json.dumps({"AC-1": "PASS", "AC-2": "PASS", "AC-3": "PASS"}))


if __name__ == "__main__":
    if not os.environ.get("OPENROUTER_API_KEY"):
        raise SystemExit("Set OPENROUTER_API_KEY")
    asyncio.run(asyncio.wait_for(main(), timeout=180))
