from dataclasses import dataclass

import httpx2
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionChunk
from pydantic import SecretStr


class TurnClient(AsyncOpenAI):
    """One turn per client. LiveKit 1.9.7 drops the provider finish reason."""

    finish_reason: str | None = None
    has_tool_delta: bool = False

    def reset_stream(self) -> None:
        self.finish_reason = None
        self.has_tool_delta = False

    def _process_response_data[T](
        self, *, data: object, cast_to: type[T], response: httpx2.Response
    ) -> T:
        item = super()._process_response_data(
            data=data, cast_to=cast_to, response=response
        )
        if isinstance(item, ChatCompletionChunk):
            for choice in item.choices:
                if choice.index != 0:
                    raise ValueError("Unexpected model choice")
                if self.finish_reason is not None:
                    # OpenRouter repeats the terminal choice in its usage trailer.
                    delta = choice.delta.model_dump(exclude_none=True)
                    if (
                        item.usage is None
                        or choice.finish_reason != self.finish_reason
                        or delta.pop("content", "") != ""
                        or delta.pop("role", "assistant") != "assistant"
                        or delta
                    ):
                        raise ValueError("Unexpected choice after model output")
                if choice.delta.tool_calls:
                    self.has_tool_delta = True
                self.finish_reason = choice.finish_reason
        return item


@dataclass(frozen=True)
class OpenRouter:
    key: SecretStr
    model: str
    timeout: float
    retries: int
    transport: httpx2.AsyncBaseTransport | None = None

    def client(self) -> TurnClient:
        return TurnClient(
            api_key=self.key.get_secret_value(),
            base_url="https://openrouter.ai/api/v1",
            max_retries=0,
            timeout=self.timeout,
            http_client=httpx2.AsyncClient(transport=self.transport),
        )
