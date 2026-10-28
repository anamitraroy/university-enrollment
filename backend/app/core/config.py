from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables (and .env when present)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://enrollment:change-me@localhost:5432/enrollment"
    log_level: str = "INFO"
    log_json: bool = True

    # API
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8080"]
    db_pool_size: int = 5
    db_max_overflow: int = 10
    search_similarity_threshold: float = 0.4

    @property
    def psycopg_dsn(self) -> str:
        """The same URL in the form libpq/psycopg expects (no SQLAlchemy driver suffix)."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
