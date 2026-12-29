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
    # 自定义接口地址的白名单：逗号分隔的主机名、IP 或网段（如 127.0.0.1,10.0.0.0/8）。
    # 留空表示只允许公网地址，内网/回环/保留地址一律拒绝。
    llm_allowed_hosts: str = ""

    def allowed_llm_hosts(self) -> list[str]:
        return [item.strip() for item in self.llm_allowed_hosts.replace(";", ",").split(",") if item.strip()]

    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    def resolved_data_dir(self) -> Path:
        path = Path(self.data_dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path
