from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ReferHub"
    database_url: str = (
        "postgresql+asyncpg://referhub:referhub_dev_password@127.0.0.1:5432/referhub_db"
    )
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    env: str = "development"
    ingestion_scope: str = "all_india"
    admin_emails: str = ""
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    jsearch_api_key: str | None = None
    adzuna_app_id: str | None = None
    adzuna_app_key: str | None = None
    serper_api_key: str | None = None
    google_cse_api_key: str | None = None
    google_cse_cx: str | None = None
    jwt_secret_key: str = "referhub-dev-jwt-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440

    razorpay_key_id: str | None = None
    razorpay_key_secret: str | None = None
    referral_fee_inr: int = 499

    apple_iap_shared_secret: str | None = None
    apple_bundle_id: str = "in.referhub.app"
    apple_issuer_id: str | None = None
    apple_key_id: str | None = None
    apple_private_key: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def admin_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    @property
    def razorpay_enabled(self) -> bool:
        return bool(self.razorpay_key_id and self.razorpay_key_secret)

    @property
    def apple_server_api_enabled(self) -> bool:
        return bool(self.apple_issuer_id and self.apple_key_id and self.apple_private_key)

    @property
    def apple_iap_enabled(self) -> bool:
        return bool(self.apple_server_api_enabled or self.apple_iap_shared_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
