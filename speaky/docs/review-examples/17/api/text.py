from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from runtimes.text import Busy, TextRuntime


class Turn(BaseModel):
    request_id: str
    text: str = Field(min_length=1)


def register(app: FastAPI, runtime: TextRuntime):
    @app.post("/turn")
    async def text_turn(turn: Turn):
        try:
            return {"reply": await runtime.run(turn.request_id, turn.text)}
        except Busy:
            raise HTTPException(503, "unavailable") from None
