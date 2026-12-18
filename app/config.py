from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Loaded from environment variables, then .env. Secrets are SecretStr so they never print."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./app.db"
    token_encryption_key: SecretStr = SecretStr("")

    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_redirect_uri: str = "http://localhost:8000/oauth/google/callback"

    # Where n8n runs, as this machine reaches it. The webhook URL is built from these unless N8N_WEBHOOK_URL is set.
    n8n_host: str = "localhost"
    n8n_port: int = 5678
    n8n_webhook_path: str = "competitive-analysis"
    n8n_webhook_url: str = ""
    # A running n8n container to load the workflow into (docker exec). Empty: the service in n8n/docker-compose.yml.
    n8n_container: str = ""
    n8n_trigger_secret: SecretStr = SecretStr("")
    n8n_callback_secret: SecretStr = SecretStr("")
    callback_base_url: str = "http://host.docker.internal:8000"

    # Used only by scripts/n8n_setup.py to create the n8n credentials. The backend never calls these APIs.
    serper_api_key: SecretStr = SecretStr("")
    aws_bearer_token_bedrock: SecretStr = SecretStr("")
    aws_region: str = "us-east-1"
    # How n8n signs Bedrock calls: "api_key" (AWS_BEARER_TOKEN_BEDROCK) or "iam" (the keys of AWS_PROFILE).
    bedrock_auth: str = "api_key"
    aws_profile: str = "default"
    # A Claude model or inference profile ID this AWS account can invoke.
    bedrock_model_id: str = "global.anthropic.claude-opus-5-5"

    callback_token_ttl_minutes: int = 30
    stale_job_minutes: int = 10
    oauth_state_ttl_minutes: int = 10
    # How long a login's bearer token lasts. Logout ends it sooner.
    auth_token_ttl_minutes: int = 24 * 60
    # How often the watchdog fails stale jobs and stuck emails. 0 turns the loop off (tests).
    watchdog_interval_seconds: int = 60
    # First wait before retrying a Gmail 429/5xx; doubles each try.
    gmail_retry_base_seconds: float = 1.0

    @property
    def n8n_base_url(self) -> str:
        return f"http://{self.n8n_host}:{self.n8n_port}"

    @model_validator(mode="after")
    def _derive_webhook_url(self) -> "Settings":
        if not self.n8n_webhook_url:
            self.n8n_webhook_url = f"{self.n8n_base_url}/webhook/{self.n8n_webhook_path}"
        return self


settings = Settings()
