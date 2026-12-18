from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Loaded from environment variables, then .env. Secrets are SecretStr so they never print."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./app.db"
    token_encryption_key: SecretStr = SecretStr("")

    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_redirect_uri: str = "http://localhost:8000/oauth/google/callback"

    n8n_webhook_url: str = "http://localhost:5678/webhook/competitive-analysis"
    n8n_trigger_secret: SecretStr = SecretStr("")
    n8n_callback_secret: SecretStr = SecretStr("")
    callback_base_url: str = "http://host.docker.internal:8000"

    # Used only by scripts/n8n_setup.py to create the n8n credentials. The backend never calls these APIs.
    serper_api_key: SecretStr = SecretStr("")
    aws_bearer_token_bedrock: SecretStr = SecretStr("")
    aws_region: str = "us-east-1"

    callback_token_ttl_minutes: int = 30
    stale_job_minutes: int = 10
    oauth_state_ttl_minutes: int = 10
    # How often the watchdog fails stale jobs and stuck emails. 0 turns the loop off (tests).
    watchdog_interval_seconds: int = 60
    # First wait before retrying a Gmail 429/5xx; doubles each try.
    gmail_retry_base_seconds: float = 1.0


settings = Settings()
