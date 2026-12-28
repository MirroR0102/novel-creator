from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    jwt_secret: str = ""
    jwt_expire_minutes: int = 60 * 24 * 7
    encryption_key: str = ""
    data_dir: Path = PROJECT_ROOT / "data"
    host: str = "127.0.0.1"
    port: int = 8000
    cert_check_host: str = "127.0.0.1"
    cert_check_port: int = 443
    cert_alert_webhook: str = ""

    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    def resolved_data_dir(self) -> Path:
        path = Path(self.data_dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path
