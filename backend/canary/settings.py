from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):  # §16; more vars arrive with the phases that use them
    model_config = SettingsConfigDict(env_prefix="CANARY_")
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    db_path: str = "./data/canary.db"
    default_seed: int = Field(42, ge=0, le=2**31 - 1)
    warmup_days: int = Field(28, ge=1, le=35)  # the metric ring buffer holds 35 days


settings = Settings()
