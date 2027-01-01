import json

import httpx2


class Provider(httpx2.AsyncBaseTransport):
    def __init__(self, ending: str = "stop") -> None:
        self.ending = ending
        self.requests: list[str] = []
        self.closed = False

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if request.method != "POST":
            return httpx2.Response(200)
        self.requests.append((await request.aread()).decode())
        body = json.loads(self.requests[-1])
        extraction = body.get("response_format") or body.get("tools")
        prompt = json.loads(self.requests[-1])["messages"][0]["content"]
        content = "{}" if extraction else "new reply"
        if prompt.startswith("Проверь извлечение"):
            content = json.dumps(
                dict(
                    act="ordinary",
                    trial_intent=None,
                    trial_quote=None,
                    time="none",
                    rejected=[],
                )
            )
        if prompt.startswith("Проверь текст ответа"):
            content = json.dumps(dict(safe=True, topic="none", quote=None))
        events = [
            {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "synthetic",
                "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
            }
            for delta, reason in [
                (
                    {
                        "role": "assistant",
                        "content": content,
                    },
                    None,
                ),
                ({}, "stop" if extraction else self.ending),
            ]
        ]
        data = f"data: {json.dumps(events[0])}\n\n"
        if not extraction and self.ending == "provider_error":
            data += 'data: {"error":{"message":"provider failed","code":500}}\n\n'
        elif extraction or self.ending != "eof":
            data += f"data: {json.dumps(events[1])}\n\n"
        if extraction or self.ending != "eof":
            data += "data: [DONE]\n\n"
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=data,
        )

    async def aclose(self) -> None:
        self.closed = True
