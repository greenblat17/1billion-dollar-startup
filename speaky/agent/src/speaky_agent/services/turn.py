from collections.abc import Sequence
from typing import Protocol
from uuid import uuid4

from speaky_agent.domain.ids import MessageID, RequestID, StudentID, WorkflowID
from speaky_agent.domain.turn import Claim, Completed, Output, Reply, Result, Turn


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
        replies: Sequence[Reply],
        *,
        final_workflow_id: WorkflowID | None = None,
    ) -> Completed:
        questions = sum(reply.question is not None for reply in replies)
        if questions > 1 or (questions and final_workflow_id is not None):
            raise ValueError("Only a non-final turn can ask one question")
        result = Completed(
            turn_id=claim.turn_id,
            messages=tuple(
                Output(
                    message_id=MessageID(str(uuid4())),
                    text=reply.text,
                    question=reply.question,
                    workflow_instance_id=final_workflow_id
                    if index == len(replies) - 1
                    else None,
                )
                for index, reply in enumerate(replies)
            ),
        )
        await self.repository.complete(claim, result)
        return result
