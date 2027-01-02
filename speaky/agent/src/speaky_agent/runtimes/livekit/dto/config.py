from typing import Self
from urllib.parse import urlsplit

from pydantic import PositiveFloat, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        frozen=True,
        hide_input_in_errors=True,
        allow_inf_nan=False,
        str_min_length=1,
        str_strip_whitespace=True,
    )

    livekit_agent_name: str
    core_url: str
    agent_to_core_token: SecretStr
    agent_io_timeout: PositiveFloat
    voice_startup_seconds: PositiveFloat = 30
    voice_lease_seconds: PositiveFloat = 30
    voice_renew_seconds: PositiveFloat = 10
    voice_poll_seconds: PositiveFloat = 0.15
    voice_hard_cap_seconds: PositiveFloat = 1500

    @model_validator(mode="after")
    def check_worker(self) -> Self:
        url = urlsplit(self.core_url)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.query
            or url.fragment
            or url.path not in ("", "/")
        ):
            raise ValueError("Invalid Core HTTPS origin")
        if not self.agent_to_core_token.get_secret_value().strip():
            raise ValueError("Missing credential")
        if (
            self.voice_poll_seconds + self.voice_renew_seconds + self.agent_io_timeout
            >= self.voice_lease_seconds
        ):
            raise ValueError("Lease must allow a renewal and I/O")
        return self


class Providers(BaseSettings):
    model_config = SettingsConfigDict(
        frozen=True,
        hide_input_in_errors=True,
        str_min_length=1,
        str_strip_whitespace=True,
    )
    soniox_api_key: SecretStr
    eleven_api_key: SecretStr
    openrouter_api_key: SecretStr
    voice_stt_model: str
    voice_tts_model: str
    voice_tts_voice_id: str
    agent_model: str
