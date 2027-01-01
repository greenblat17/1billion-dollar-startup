"""Opt-in live Agent evaluation against private Core and PostgreSQL instances."""

import argparse
import asyncio
import hashlib
import json
import subprocess
import time
from pathlib import Path

import httpx2
import speaky_agent
from pydantic import SecretStr
from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.runtimes.livekit.session import LiveKit

from .checks import STATES, effects
from .fixture import sandbox
from .judge import HERE, key
from .trace import collect_completion


class Meter(httpx2.AsyncHTTPTransport):
    def __init__(self, ledger, calls, limit):
        self.calls = calls
        # Retry only TCP/TLS setup. A sent generation must never be replayed.
        super().__init__(retries=2)
        self.ledger = ledger
        self.limit = limit

    async def handle_async_request(self, request):
        if request.method != "POST":
            return await super().handle_async_request(request)
        if sum(item["cost"] for item in self.ledger) + 0.006 > self.limit:
            raise RuntimeError("Series spending limit")
        entry = {"cost": 0.006, "estimated": True}
        self.ledger.append(entry)
        self.calls.append(entry)
        start = time.monotonic()
        response = await super().handle_async_request(request)
        entry["status"] = response.status_code
        raw = await response.aread()
        entry["seconds"] = round(time.monotonic() - start, 3)
        for line in raw.splitlines():
            if not line.startswith(b"data: {"):
                continue
            chunk = json.loads(line[6:])
            entry.update(generation=chunk.get("id"), model=chunk.get("model"))
            collect_completion(entry, chunk)
            if usage := chunk.get("usage"):
                entry.update(tokens=usage["total_tokens"])
                if usage.get("cost") is not None:
                    entry.update(cost=usage["cost"], estimated=False)
        return httpx2.Response(
            response.status_code,
            headers={"content-type": response.headers["content-type"]},
            content=raw,
        )


async def run(args):
    ledger = []
    cases = json.loads(args.cases.read_text())[: args.count]
    if not cases or any(c["trial"] not in STATES | {"open"} for c in cases):
        raise ValueError("Empty or archived dataset")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    fingerprint = hashlib.sha256(args.cases.read_bytes()).hexdigest()
    package = Path(speaky_agent.__file__).parent
    code = hashlib.sha256()
    for path in sorted(package.rglob("*.py")):
        code.update(str(path.relative_to(package)).encode())
        code.update(path.read_bytes())
    credentials = SecretStr(key())
    with args.out.open("x") as out:
        async with sandbox() as lab:
            slots = asyncio.Semaphore(args.parallelism)
            failed = False
            errors = 0

            async def dialogue(n, case, name):
                nonlocal failed, errors
                async with slots:
                    if failed:
                        return
                    calls = []
                    turns = []
                    row = dict(
                        revision=revision,
                        agent=code.hexdigest(),
                        dataset=fingerprint,
                        case=case,
                        repeat=n,
                        model=name,
                        turns=turns,
                    )
                    student = await lab.register()
                    try:
                        for text in case["student"]:
                            model = LiveKit(
                                OpenRouter(
                                    credentials,
                                    name,
                                    30,
                                    0,
                                    Meter(ledger, calls, args.usd),
                                )
                            )
                            start = time.monotonic()
                            first_call = len(calls)
                            result = await lab.turn(student, text, model)
                            turns.append(
                                dict(
                                    result,
                                    call_range=[first_call, len(calls)],
                                    seconds=round(time.monotonic() - start, 3),
                                )
                            )
                        row["errors"] = effects(case, turns)
                        row["semantic_review"] = "pending"
                    except Exception as error:
                        row["error"] = type(error).__name__
                        row["errors"] = [
                            "incomplete"
                            if len(turns) != len(case["student"])
                            else "validation error"
                        ]
                    errors += bool(row["errors"])
                    row["calls"] = calls
                    print(
                        json.dumps(row, ensure_ascii=False, default=str),
                        file=out,
                        flush=True,
                    )
                    total = sum(call["cost"] for call in ledger)
                    print(
                        name,
                        case["id"],
                        n,
                        len(turns),
                        row["errors"],
                        len(ledger),
                        round(total, 6),
                        flush=True,
                    )
                    if any(c["estimated"] for c in calls):
                        failed = True

            async with asyncio.TaskGroup() as group:
                for n in range(args.first_repeat, args.repeat):
                    for case in cases:
                        for name in args.models if n % 2 == 0 else args.models[::-1]:
                            group.create_task(dialogue(n, case, name))
            if (
                failed
                or not ledger
                or sum(x["cost"] for x in ledger) + 0.006 > args.usd
            ):
                raise SystemExit("Spending limit or missing usage. Inspect ledger.")
            print("Generation only. Semantic review pending until compare.")
            if errors:
                raise SystemExit(f"{errors} failed conversations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--paid", action="store_true", required=True)
    parser.add_argument("--cases", type=Path, default=HERE / "dev.json")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--usd", type=float, required=True)
    parser.add_argument("--parallelism", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--first-repeat", type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.first_repeat < args.repeat:
        parser.error("Expected 0 <= first-repeat < repeat")
    asyncio.run(run(args))
