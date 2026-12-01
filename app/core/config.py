from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_ALLOWED_ORIGINS = (
    "https://dealbridge-9aa9.onrender.com,"
    "http://localhost:8000,"
    "http://127.0.0.1:8000,"
    "http://localhost:5500,"
    "http://127.0.0.1:5500,"
    "http://localhost:3000,"
    "http://127.0.0.1:3000"
)


class Settings(BaseSettings):
    PROJECT_NAME: str = "DealBridge API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"

    DATABASE_URL: str | None = None
    SECRET_KEY: str | None = None
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    DEMO_MODE: bool = True
    AUTO_CREATE_TABLES: bool = False
    RATE_LIMIT_ENABLED: bool = True

    ALLOWED_ORIGINS: str = DEFAULT_ALLOWED_ORIGINS
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]


settings = Settings()
