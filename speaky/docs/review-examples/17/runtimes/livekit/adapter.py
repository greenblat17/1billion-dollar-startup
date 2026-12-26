from runtimes.text import Busy
from sdk import Session, Unavailable


class Model:
    def __init__(self, session: Session):
        self.session = session

    async def answer(self, text: str) -> str:
        try:
            reply = await self.session.generate(user_input=text)
        except Unavailable:
            raise Busy from None
        return reply["content"]
