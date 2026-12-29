import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from speaky_agent.domain.ids import MessageID, RequestID, StudentID, UpdateID
from speaky_agent.domain.turn import (
    Batch,
    Claim,
    DuplicateMessage,
    Message,
    Start,
    Turn,
    TurnError,
    replay_decision,
)
from speaky_agent.runtimes.text import TextRuntime
from speaky_agent.services.turn import TurnService


def test_batch_rejects_duplicate_messages_without_http() -> None:
    message = Message(UpdateID("1"), MessageID("2"), "hello")
    with pytest.raises(DuplicateMessage):
        Batch((message, message))


def test_replay_checks_ownership_before_input() -> None:
    assert (
        replay_decision(
            owner=StudentID("A"),
            student=StudentID("B"),
            matches_input=False,
            status="completed",
        )
        is TurnError.FORBIDDEN
    )


def test_cleanup_failure_preserves_cancellation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        entered = asyncio.Event()

        async def load(student_id: StudentID, correlation_id: str) -> None:
            entered.set()
            await asyncio.Event().wait()

        claim = Claim(uuid4(), uuid4(), datetime.now(UTC))
        repo = AsyncMock()
        repo.admit.return_value = claim
        repo.fail.side_effect = ConnectionError("private db failure")
        context = AsyncMock()
        context.load.side_effect = load
        runtime = TextRuntime(
            turns=TurnService(repo),
            context=context,
            model=AsyncMock(),
            timeout=10,
            onboarding=AsyncMock(),
            deliveries=AsyncMock(),
        )
        turn = Turn(
            RequestID("r"), StudentID("s"), Start(UpdateID("1"), MessageID("2"))
        )
        task = asyncio.create_task(runtime.run(turn, "trace"))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()
        repo.fail.assert_awaited_once_with(claim)

    asyncio.run(run())
    assert "ConnectionError" in caplog.text
    assert "private db failure" not in caplog.text
