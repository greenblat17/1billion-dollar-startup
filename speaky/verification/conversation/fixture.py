"""Run Agent turns against a disposable Core and acknowledge synthetic deliveries."""

import asyncio
import os
import secrets
import ssl
import sys
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import httpx2
from psycopg.rows import dict_row
from speaky_agent.dependencies import build_runtime
from speaky_agent.domain.delivery import Receipt
from speaky_agent.domain.ids import (
    DeliveryID,
    MessageID,
    RequestID,
    StudentID,
    UpdateID,
)
from speaky_agent.domain.turn import Batch, Completed, Message, Start, Turn
from speaky_agent.infrastructure.clients.speaky_core.client import CoreClient
from speaky_agent.infrastructure.persistence.database import Database
from speaky_agent.infrastructure.persistence.turn import PostgresTurnRepository
from speaky_agent.runtimes.text import Model
from speaky_agent.services.context import Scope

COMPOSE = Path(__file__).resolve().parents[1] / "telegram" / "compose.yaml"
IO_TIMEOUT = 10
TURN_TIMEOUT = 120


@dataclass(frozen=True)
class Lab:
    seed: Database
    agent: Database
    core: CoreClient
    observe: Callable[..., None] | None = None

    async def register(self) -> str:
        async with self.seed.transaction() as db:
            cursor = await db.execute(
                "INSERT INTO core.students (telegram_user_id) VALUES (%s) RETURNING id",
                (secrets.randbits(51) + 1,),
            )
            row = await cursor.fetchone()
            if row is None:
                raise RuntimeError("Missing synthetic student")
            return row[0]

    async def turn(
        self,
        student: str,
        text: str,
        model: Model,
        *,
        now: Callable[[], datetime] | None = None,
        deliver: Callable[[str], Awaitable[str]] | None = None,
    ) -> dict[str, object]:
        runtime = build_runtime(
            PostgresTurnRepository(
                self.agent,
                lease=TURN_TIMEOUT + IO_TIMEOUT,
                **({"now": now} if now else {}),
            ),
            core=self.core,
            model=model,
            timeout=TURN_TIMEOUT,
        )
        update = UpdateID(str(uuid4()))
        message = MessageID(str(uuid4()))
        incoming = (
            Start(update, message)
            if text == "/start"
            else Batch((Message(update, message, text),))
        )
        turn = Turn(RequestID(str(uuid4())), StudentID(student), incoming)
        result = await runtime.run(turn, turn.request_id)
        if not isinstance(result, Completed):
            raise RuntimeError(f"Agent turn {turn.request_id} failed: {result}")

        if self.observe:
            self.observe(
                "outgoing", messages=[asdict(reply) for reply in result.messages]
            )
        receipts = []
        for reply in result.messages:
            receipt = Receipt(
                request_id=turn.request_id,
                student_id=turn.student_id,
                turn_id=str(result.turn_id),
                message_id=reply.message_id,
                delivery_id=DeliveryID(str(uuid4())),
                outcome="accepted",
                external_message_id=await deliver(reply.text)
                if deliver
                else str(uuid4()),
                workflow_instance_id=reply.workflow_instance_id,
            )
            acknowledged = await runtime.acknowledge(receipt)
            if self.observe:
                self.observe(
                    "delivery", receipt=asdict(receipt), matched=acknowledged == receipt
                )
            if acknowledged != receipt:
                raise RuntimeError(f"Agent rejected delivery for {reply.message_id}")

            receipts.append(receipt)

        async with self.agent.transaction() as db:
            cursor = db.cursor(row_factory=dict_row)
            await cursor.execute(
                """SELECT t.received_at, t.trial_decision, t.trial_outcome, t.trial_lesson_id,
                          m.message_id, m.body, m.delivery_id, m.delivery_status,
                          m.external_message_id, m.workflow_instance_id,
                          m.workflow_completed_at IS NOT NULL AS completed
                   FROM agent.text_turns t JOIN agent.messages m ON m.turn_id=t.id
                   WHERE t.student_id=%s AND t.request_id=%s AND t.id=%s
                     AND t.status='completed' AND m.role='assistant'
                   ORDER BY m.sequence_no""",
                (student, turn.request_id, result.turn_id),
            )
            rows = await cursor.fetchall()
        if not rows or len(rows) != len(receipts):
            raise RuntimeError("Missing or unexpected saved replies")
        deliveries = []
        for row, receipt, reply in zip(rows, receipts, result.messages, strict=True):
            if (
                row["message_id"] != receipt.message_id
                or row["body"] != reply.text
                or row["delivery_id"] != receipt.delivery_id
                or row["delivery_status"] != receipt.outcome
                or row["external_message_id"] != receipt.external_message_id
                or row["workflow_instance_id"] != receipt.workflow_instance_id
            ):
                raise RuntimeError(f"Saved delivery mismatch for {receipt.message_id}")
            deliveries.append(
                dict(
                    message_id=row["message_id"],
                    delivery_id=row["delivery_id"],
                    outcome=row["delivery_status"],
                    external_message_id=row["external_message_id"],
                    completed=row["completed"],
                )
            )

        context = await runtime.context.load(turn.student_id, turn.request_id)
        owner = asyncio.current_task()
        if owner is None:
            raise RuntimeError("Trial lookup requires an active task")
        scope = Scope(
            turn.student_id,
            turn.request_id,
            asyncio.get_running_loop().time() + IO_TIMEOUT,
            owner,
        )
        lesson = await self.core.current_trial(scope)
        return {
            "reply": "\n".join(message.text for message in result.messages),
            "profile": asdict(context.profile),
            "trial": context.trial,
            "started": rows[0]["received_at"].isoformat(),
            "trial_decision": rows[0]["trial_decision"],
            "trial_outcome": rows[0]["trial_outcome"],
            "trial_lesson_id": rows[0]["trial_lesson_id"],
            "deliveries": deliveries,
            "turn_id": str(result.turn_id),
            "lesson": lesson is not None,
            "booking": asdict(lesson) if lesson else None,
            "messages": [reply.text for reply in result.messages],
            "final_message_id": next(
                (
                    reply.message_id
                    for reply in result.messages
                    if reply.workflow_instance_id
                ),
                None,
            ),
            "message_ids": [reply.message_id for reply in result.messages],
        }


async def _run(*command: str, env: dict[str, str]) -> str:
    process = await asyncio.create_subprocess_exec(
        *command,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(600):
            out, err = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        detail = err.decode(errors="replace")
        for key, value in env.items():
            if key.endswith(("_TOKEN", "_PASSWORD")):
                detail = detail.replace(value, "[redacted]")
        raise RuntimeError(f"{command[0]} failed: {detail[-1500:]}")
    return out.decode().strip()


@asynccontextmanager
async def sandbox(*, observe=None, event_hooks=None) -> AsyncIterator[Lab]:
    project = "speaky-tg32-" + secrets.token_hex(8)
    print("project", project, flush=True)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        ports = root / "ports.yaml"
        ports.write_text(
            "services:\n"
            '  postgres:\n    ports: ["127.0.0.1::5432"]\n'
            '  core:\n    ports: ["127.0.0.1::8443"]\n'
            "networks:\n  default:\n    internal: false\n"
        )
        env = {
            k: os.environ[k]
            for k in ("PATH", "HOME", "DOCKER_CONTEXT", "DOCKER_HOST")
            if k in os.environ
        }
        env.update(COMPOSE_PROJECT_NAME=project, TG11_TLS=directory)
        for name in (
            "POSTGRES_PASSWORD",
            "CORE_PASSWORD",
            "AGENT_PASSWORD",
            "AGENT_TO_CORE_TOKEN",
            "CORE_TO_AGENT_TOKEN",
            "TG11_BOT",
            "TG11_CASE",
            "TG11_CHAT",
            "TG11_FACT",
            "TG11_MODEL_KEY",
        ):
            env[name] = secrets.token_hex(32)

        async def compose(*args: str) -> str:
            return await _run(
                "docker",
                "compose",
                "--env-file",
                os.devnull,
                "-p",
                project,
                "-f",
                str(COMPOSE),
                "-f",
                str(ports),
                *args,
                env=env,
            )

        async def address(service: str, port: str) -> str:
            host = await compose("port", service, port)
            if not host.startswith("127.0.0.1:"):
                raise RuntimeError(f"Expected a private {service} port")
            return host

        cert = root / "cert.pem"
        key = root / "key.pem"
        await _run(
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=tg32",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            env=env,
        )
        # Core runs as UID 65532. The enclosing temporary directory is private.
        key.chmod(0o644)
        try:
            await compose("build", "core")
            await compose(
                "up", "-d", "--no-build", "--wait", "--wait-timeout", "90", "core"
            )
            pg = await address("postgres", "5432")
            api = await address("core", "8443")

            def database(role: str) -> Database:
                password = env[role.upper() + "_PASSWORD"]
                return Database(
                    f"postgresql://{role}:{password}@{pg}/speaky?sslmode=disable",
                    IO_TIMEOUT,
                )

            agent = database("agent")
            await agent.migrate()
            async with httpx2.AsyncClient(
                base_url=f"https://{api}",
                headers={"Authorization": "Bearer " + env["AGENT_TO_CORE_TOKEN"]},
                verify=ssl.create_default_context(cafile=cert),
                trust_env=False,
                event_hooks=event_hooks,
                timeout=IO_TIMEOUT,
            ) as client:
                yield Lab(database("core"), agent, CoreClient(client), observe)
        finally:
            primary = sys.exception()
            try:
                await compose("down", "-v", "--timeout", "3")
                tag = f"{project}-core:latest"
                if await _run("docker", "image", "ls", "-q", tag, env=env):
                    await _run("docker", "image", "rm", tag, env=env)
            except (OSError, RuntimeError) as error:
                if primary is None:
                    raise
                primary.add_note(f"Cleanup failed for {project}: {error}")
