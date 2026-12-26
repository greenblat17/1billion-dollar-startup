class Unavailable(Exception):
    pass


class Session:
    def __init__(self):
        self.calls = []

    async def generate(self, *, user_input: str):
        self.calls.append(user_input)
        if user_input == "offline":
            raise Unavailable
        return {"content": user_input.upper()}
