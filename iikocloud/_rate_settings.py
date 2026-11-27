from pydantic import BaseModel, field_validator


class RateLimitSettings(BaseModel):
    """Настройки rate limiting для одного метода API."""

    max_requests: int
    time_window_seconds: float

    @field_validator("max_requests")
    @classmethod
    def validate_max_requests(cls, v: int) -> int:
        if v < 1:
            raise ValueError("max_requests должен быть >= 1")
        return v

    @field_validator("time_window_seconds")
    @classmethod
    def validate_time_window(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("time_window_seconds должен быть > 0")
        return v
