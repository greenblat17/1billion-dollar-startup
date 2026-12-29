from collections.abc import Sequence
from typing import Protocol
from uuid import uuid4

from speaky_agent.domain.ids import MessageID, RequestID, StudentID, WorkflowID
from speaky_agent.domain.turn import Claim, Completed, Output, Result, Turn


class TurnRepository(Protocol):
    async def admit(self, turn: Turn) -> Claim | Result: ...
    async def lookup(self, student_id: StudentID, request_id: RequestID) -> Result: ...
    async def complete(self, claim: Claim, result: Completed) -> None: ...
    async def fail(self, claim: Claim) -> None: ...


class TurnService:
    def __init__(self, repository: TurnRepository) -> None:
        self.repository = repository

    async def lookup(self, student_id: StudentID, request_id: RequestID) -> Result:
        return await self.repository.lookup(student_id, request_id)

    async def admit(self, turn: Turn) -> Claim | Result:
        return await self.repository.admit(turn)

    async def fail(self, claim: Claim) -> None:
        await self.repository.fail(claim)

    async def complete(
        self,
        claim: Claim,
        texts: Sequence[str],
        *,
        final_workflow_id: WorkflowID | None = None,
    ) -> Completed:
        result = Completed(
            turn_id=claim.turn_id,
            messages=tuple(
                Output(
                    message_id=MessageID(str(uuid4())),
                    text=text,
                    workflow_instance_id=final_workflow_id
                    if index == len(texts) - 1
                    else None,
                )
                for index, text in enumerate(texts)
            ),
        )
        await self.repository.complete(claim, result)
        return result
