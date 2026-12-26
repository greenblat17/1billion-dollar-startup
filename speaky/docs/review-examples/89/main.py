from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from sdk import Session, Unavailable


class Turn(BaseModel):
    request_id: str
    text: str = Field(min_length=1)


def create_app(session: Session, completed: dict[str, str]):
    app = FastAPI()

    @app.post("/turn")
    async def text_turn(turn: Turn):
        if turn.request_id not in completed:
            try:
                reply = await session.generate(user_input=turn.text)
            except Unavailable:
                raise HTTPException(503, "unavailable") from None
            completed[turn.request_id] = reply["content"]
        return {"reply": completed[turn.request_id]}

    return app
