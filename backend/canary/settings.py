from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):  # §16; more vars arrive with the phases that use them
    model_config = SettingsConfigDict(env_prefix="CANARY_")
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)


settings = Settings()
