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

    # Landing zone: Azure Blob Storage + Storage Queue (Azurite locally). Either a connection string,
    # or account URLs with Microsoft Entra ID (DefaultAzureCredential: managed identity in Azure).
    azure_storage_connection_string: str = ""
    azure_storage_blob_url: str = ""          # e.g. https://<account>.blob.core.windows.net
    azure_storage_queue_url: str = ""         # e.g. https://<account>.queue.core.windows.net
    landing_container: str = "landing"
    landing_queue: str = "landing-events"
    ingest_send_events: bool = True           # the API sends the blob-created event itself (Azurite has no
                                              # Event Grid); set false when Event Grid delivers it in Azure
    ingest_max_upload_mb: int = 25
    ingest_scan_interval_s: float = 300.0     # safety net: list the container for files no event announced
    ingest_run_forecast: bool = True          # run a new forecast after each successful load
    ingest_max_attempts: int = 5              # deliveries of one event before it is given up on

    # Plain-language features: a chat model with tool calling. Off until a provider is set.
    #   ollama  a local open-weights model served by Ollama (the Compose default; `make ai` starts it)
    #   openai  any OpenAI-compatible chat-completions API (OpenAI, vLLM, LM Studio, Gemini's compatible endpoint)
    #   azure   Azure OpenAI (the AZURE_OPENAI_* settings below)
    llm_provider: str = ""
    llm_base_url: str = ""                    # e.g. http://ollama:11434, or https://api.openai.com
    llm_api_key: str = ""                     # not needed for Ollama
    llm_model: str = ""                       # e.g. qwen2.5:7b
    llm_timeout_s: float = 180.0              # a local model on a CPU can take a while
    llm_temperature: float | None = 0.2       # low: answers should stick to the tool results (not sent to Azure)
    azure_openai_endpoint: str = ""           # e.g. https://<resource>.openai.azure.com
    azure_openai_api_key: str = ""
    azure_openai_deployment: str = ""         # the model deployment name
    azure_openai_api_version: str = "2024-10-21"
    azure_openai_timeout_s: float = 60.0
    assistant_max_tool_rounds: int = 6
    assistant_time_budget_s: float = 300.0    # one question, all rounds (nginx waits 330 s)
    assistant_questions_per_hour: int = 30    # per user

    @property
    def storage_configured(self) -> bool:
        urls = bool(self.azure_storage_blob_url and self.azure_storage_queue_url)
        return bool(self.azure_storage_connection_string) or urls

    @property
    def ai_configured(self) -> bool:
        if self.llm_provider == "azure":
            return bool(self.azure_openai_endpoint and self.azure_openai_api_key and self.azure_openai_deployment)
        if self.llm_provider in ("ollama", "openai"):
            return bool(self.llm_base_url and self.llm_model)
        return False

    @property
    def llm_model_name(self) -> str:
        return self.azure_openai_deployment if self.llm_provider == "azure" else self.llm_model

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
