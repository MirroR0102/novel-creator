from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 生产环境密钥的最小长度；示例配置里的占位串往往也够长，所以要单独按内容再拦一次。
SECRET_MIN_LENGTH = 32
SECRET_PLACEHOLDER_MARKERS = (
    "please-change",
    "please_change",
    "change-this",
    "change_this",
    "changeme",
    "change-me",
    "replace-me",
    "your-secret",
    "example",
    "placeholder",
    "insecure",
    "test-secret",
    "test-encryption",
)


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
    # 是否开放注册；设为 false 时只保留已有账号登录，不引入邀请码。
    allow_registration: bool = True
    # 服务器端试用模型。Key 只从环境变量读取，不返回给前端。留空则不启用试用。
    trial_llm_api_key: str = ""
    trial_llm_daily_calls: int = 30
    trial_llm_daily_chars: int = 30000

    def allowed_llm_hosts(self) -> list[str]:
        return [item.strip() for item in self.llm_allowed_hosts.replace(";", ",").split(",") if item.strip()]

    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    def validate_production_secrets(self) -> None:
        """生产环境启动前的密钥检查：必须足够长，且不能是示例里的占位串。

        报错只指明是哪一项不合规，绝不把密钥内容写进日志或异常信息。
        """
        problems: list[str] = []
        for name, value in (("JWT_SECRET", self.jwt_secret), ("ENCRYPTION_KEY", self.encryption_key)):
            cleaned = value.strip()
            lowered = cleaned.lower()
            if not cleaned:
                problems.append(f"{name} 未设置")
            elif len(cleaned) < SECRET_MIN_LENGTH:
                problems.append(f"{name} 长度不足 {SECRET_MIN_LENGTH} 个字符")
            elif any(marker in lowered for marker in SECRET_PLACEHOLDER_MARKERS):
                problems.append(f"{name} 仍是示例占位串，请换成随机字符串")
        if problems:
            raise RuntimeError("生产环境密钥不合规：" + "；".join(problems))

    def resolved_data_dir(self) -> Path:
        path = Path(self.data_dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path
