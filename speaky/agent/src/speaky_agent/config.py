from typing import Self
from urllib.parse import urlsplit

from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict
from pydantic import (
    FilePath,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(hide_input_in_errors=True, frozen=True)

    database_url: SecretStr

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        url = value.get_secret_value()
        if not url.startswith(("postgresql://", "postgres://")):
            raise ValueError("Expected a PostgreSQL connection URL")

        try:
            options = conninfo_to_dict(url)
        except ProgrammingError:
            raise ValueError("Invalid PostgreSQL connection URL") from None

        if not (
            options.get("host") or options.get("hostaddr") or options.get("dbname")
        ):
            raise ValueError("Expected a PostgreSQL host or database name")

        for port in str(options.get("port", "")).split(","):
            if not port:
                continue
            digits = port.lstrip("0")
            if (
                not digits.isascii()
                or not digits.isdecimal()
                or len(digits) > 5
                or int(digits) > 65_535
            ):
                raise ValueError("Invalid PostgreSQL port")
        return value


class TextSettings(BaseSettings):
    model_config = SettingsConfigDict(
        hide_input_in_errors=True, frozen=True, allow_inf_nan=False, str_min_length=1
    )

    core_to_agent_token: SecretStr
    agent_to_core_token: SecretStr
    core_url: str
    openrouter_api_key: SecretStr
    agent_lock_file: FilePath
    agent_model: str
    agent_io_timeout: PositiveFloat
    agent_turn_timeout: PositiveFloat
    agent_lease_seconds: PositiveFloat
    agent_max_body_bytes: PositiveInt
    agent_model_retries: NonNegativeInt
    voice_startup_seconds: PositiveFloat | None = None

    @model_validator(mode="after")
    def check_text(self) -> Self:
        if not self.agent_lock_file.is_absolute():
            raise ValueError("Agent lock file path must be absolute")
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
        secrets = (
            self.core_to_agent_token,
            self.agent_to_core_token,
            self.openrouter_api_key,
        )
        if len(set(secrets)) != 3 or any(
            not secret.get_secret_value().strip() for secret in secrets
        ):
            raise ValueError("Separate nonempty credentials required")
        if self.agent_lease_seconds <= self.agent_turn_timeout:
            raise ValueError("Lease must cover the turn")
        return self
