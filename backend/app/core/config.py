from functools import lru_cache
from urllib.parse import quote

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables (and .env when present).

    The database URL is built from the POSTGRES_* parts with URL-encoding, so passwords
    containing @ : / # % etc. work. DATABASE_URL, if set, overrides the parts entirely.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_user: str = "enrollment"
    postgres_password: str = "change-me"
    postgres_db: str = "enrollment"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    database_url: str | None = None

    log_level: str = "INFO"
    log_json: bool = True

    # API
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8080"]
    db_pool_size: int = 5
    db_max_overflow: int = 10
    search_similarity_threshold: float = 0.4

    # Authentication
    session_cookie_name: str = "enroll_session"
    session_cookie_secure: bool = False          # set true when served over HTTPS
    session_absolute_hours: int = 8
    session_idle_minutes: int = 30
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    admin_email: str = ""                        # bootstrap admin, created only if no users exist
    admin_password: str = ""
    admin_full_name: str = "Administrator"

    # Integration with the (mock) SIS
    sis_base_url: str = "http://localhost:9000"
    sis_api_token: str = ""
    sis_timeout_s: float = 5.0
    outbox_max_attempts: int = 6
    outbox_backoff_base_s: float = 2.0
    outbox_backoff_cap_s: float = 60.0
    outbox_lease_s: int = 60
    worker_poll_interval_s: float = 1.0
    worker_batch_size: int = 10

    # Inbound sync of student activity from the (mock) LMS
    lms_base_url: str = "http://localhost:9100"
    lms_api_token: str = ""
    lms_timeout_s: float = 5.0
    lms_page_size: int = 200
    lms_max_pages_per_run: int = 20      # bounds one run; a backlog continues on the next run
    lms_sync_interval_s: float = 30.0    # wait between runs once caught up
    lms_backoff_base_s: float = 5.0
    lms_backoff_cap_s: float = 300.0

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        user, password, db = (quote(v, safe="") for v in (self.postgres_user, self.postgres_password,
                                                           self.postgres_db))
        return f"postgresql+psycopg://{user}:{password}@{self.postgres_host}:{self.postgres_port}/{db}"

    @property
    def psycopg_dsn(self) -> str:
        """The same URL in the form libpq/psycopg expects (no SQLAlchemy driver suffix)."""
        return self.sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
