from ipaddress import ip_address
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    CV_ANALYZER_API_KEY: SecretStr | None = None
    MONGO_URI: SecretStr = SecretStr("mongodb://localhost:27017")
    DB_NAME: str = "cv_analyzer"
    MONGO_TIMEOUT_MS: int = Field(default=3000, ge=100, le=30_000)

    OPENAI_API_KEY: SecretStr = SecretStr("")
    DEFAULT_MODEL: str = "gpt-4o-mini"
    OPENAI_TIMEOUT_SECONDS: float = Field(default=30, gt=0, le=120)

    MAX_UPLOAD_BYTES: int = Field(default=10 * 1024 * 1024, ge=1, le=50 * 1024 * 1024)
    MAX_PDF_PAGES: int = Field(default=8, ge=1, le=20)
    MAX_EXTRACTED_CHARS: int = Field(default=24_000, ge=200, le=100_000)
    OCR_DPI: int = Field(default=200, ge=100, le=300)
    OCR_TIMEOUT_SECONDS: float = Field(default=15, gt=0, le=120)
    POPPLER_BIN: str = ""
    TESSERACT_CMD: str = ""
    RETENTION_HOURS: int = Field(default=24, ge=1, le=720)

    RATE_LIMIT_REQUESTS: int = Field(default=20, ge=1, le=1000)
    RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=1, le=3600)
    CORS_ORIGINS: str = "http://127.0.0.1:5500,http://localhost:5500"

    @field_validator("CV_ANALYZER_API_KEY")
    @classmethod
    def validate_operator_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            key = value.get_secret_value()
            if not 32 <= len(key) <= 256 or not all(33 <= ord(char) <= 126 for char in key):
                raise ValueError("Use a 32–256 character printable ASCII operator key.")
        return value

    @field_validator("CORS_ORIGINS")
    @classmethod
    def validate_cors_origins(cls, value: str) -> str:
        origins = [part.strip() for part in value.split(",") if part.strip()]
        for origin in origins:
            parsed = urlsplit(origin)
            host = parsed.hostname
            if (
                parsed.scheme not in ("http", "https")
                or host is None
                or parsed.username is not None
                or parsed.path
                or "?" in origin
                or "#" in origin
            ):
                raise ValueError("Use exact HTTP(S) loopback CORS origins.")
            _ = parsed.port
            if host != "localhost":
                try:
                    loopback = ip_address(host).is_loopback
                except ValueError:
                    loopback = False
                if not loopback:
                    raise ValueError("Use exact HTTP(S) loopback CORS origins.")
        return ",".join(origins)

    @property
    def cors_origins(self) -> list[str]:
        return self.CORS_ORIGINS.split(",") if self.CORS_ORIGINS else []


settings = Settings()
