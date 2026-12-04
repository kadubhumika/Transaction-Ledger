"""ALL configuration lives here. Nothing else in the app reads os.environ.

Values come from (highest priority first):
    1. real environment variables   <- Render / Docker / CI set these
    2. the .env file                <- local development only, never committed
    3. the defaults below

The app refuses to start, with a readable message, if a required value is
missing or invalid, instead of failing later with a confusing error (or worse,
running with an insecure default).
"""
import os
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Anchored to the project folder (not the current directory), so it works no
# matter where uvicorn is started from. ENV_FILE lets tests ignore the real .env.
_ENV_FILE = os.environ.get("ENV_FILE") or str(PROJECT_ROOT / ".env")

DEFAULT_CORS_ORIGINS = (
    "https://transaction-ledger-frontend.onrender.com,"
    "http://localhost:5500,http://127.0.0.1:5500"
)


class Settings(BaseSettings):

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",               # unknown names (e.g. the old ALGORIYHM typo) are ignored
        hide_input_in_errors=True,    # validation errors never echo a secret value
    )

    # ---- required -------------------------------------------------------
    # SecretStr: printing / logging a Settings object shows "**********".
    SECRET_KEY: SecretStr = Field(min_length=32)
    DATABASE_URL: SecretStr

    # ---- optional -------------------------------------------------------
    REDIS_URL: SecretStr = SecretStr("redis://localhost:6380/0")

    # Brevo transactional-email API key. It was previously (misleadingly) named
    # SMTP_PASSWORD, which is still accepted so existing deployments keep working.
    BREVO_API_KEY: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("BREVO_API_KEY", "SMTP_PASSWORD"),
    )
    BREVO_SENDER_EMAIL: str = "kadubhumika2468@gmail.com"   # must be a verified Brevo sender

    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, gt=0, le=1440)
    BCRYPT_ROUNDS: int = Field(default=12, ge=4, le=16)

    CORS_ORIGINS: str = DEFAULT_CORS_ORIGINS                 # comma-separated

    DB_POOL_SIZE: int = Field(default=20, ge=1)
    DB_MAX_OVERFLOW: int = Field(default=30, ge=0)

    FRAUD_ENABLED: bool = True
    FRAUD_VELOCITY_LIMIT: int = Field(default=3, ge=0)

    # ---- derived --------------------------------------------------------
    @property
    def sqlalchemy_url(self) -> str:
        """Render/Neon/Heroku give 'postgres://' or 'postgresql://'; SQLAlchemy
        needs the driver name too."""
        url = self.DATABASE_URL.get_secret_value().strip()
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg2://" + url[len("postgresql://"):]
        return url

    @property
    def cors_origins_list(self) -> list:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as e:
        # Names and reasons only, never the values.
        problems = "\n".join(
            f"  - {'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
            for err in e.errors(include_input=False)
        )
        raise RuntimeError(
            "Invalid configuration:\n" + problems +
            "\n\nCopy .env.example to .env and fill it in (locally), or set the "
            "variables in your hosting dashboard (Render)."
            "\nGenerate a SECRET_KEY with:  "
            'python -c "import secrets; print(secrets.token_urlsafe(48))"'
        ) from None


settings = get_settings()
