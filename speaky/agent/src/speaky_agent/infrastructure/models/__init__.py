from dataclasses import dataclass

import httpx2
from openai import AsyncOpenAI
from pydantic import SecretStr


@dataclass(frozen=True)
class OpenRouter:
    key: SecretStr
    model: str
    timeout: float
    retries: int
    transport: httpx2.AsyncBaseTransport | None = None

    def client(self) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=self.key.get_secret_value(),
            base_url="https://openrouter.ai/api/v1",
            max_retries=0,
            timeout=self.timeout,
            http_client=httpx2.AsyncClient(transport=self.transport),
        )
