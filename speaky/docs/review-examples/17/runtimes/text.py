from typing import Protocol


class Reply(Protocol):
    async def answer(self, text: str) -> str: ...


class Busy(Exception):
    pass


class TextRuntime:
    def __init__(self, model: Reply, completed: dict[str, str]):
        self.model = model
        self.completed = completed

    async def run(self, request_id: str, text: str) -> str:
        if request_id not in self.completed:
            self.completed[request_id] = await self.model.answer(text)
        return self.completed[request_id]
