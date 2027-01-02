from pydantic import BaseModel, ConfigDict


class Structured(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, str_min_length=1
    )
