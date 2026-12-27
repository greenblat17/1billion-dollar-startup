from dataclasses import dataclass

import httpx2
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionChunk
from pydantic import SecretStr


class TurnClient(AsyncOpenAI):
    """One generation per client. LiveKit 1.9.7 drops the provider finish reason."""

    finish_reason: str | None = None

    def _process_response_data[T](
        self, *, data: object, cast_to: type[T], response: httpx2.Response
    ) -> T:
        item = super()._process_response_data(
            data=data, cast_to=cast_to, response=response
        )
        if isinstance(item, ChatCompletionChunk):
            for choice in item.choices:
                if self.finish_reason is not None or choice.index != 0:
                    raise ValueError("Unexpected choice after model output")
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
