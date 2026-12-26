from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict
from pydantic import SecretStr, field_validator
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
