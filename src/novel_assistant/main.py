from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from novel_assistant.config import Settings
from novel_assistant.cert_status import CertWatcher
from novel_assistant.conversations import interrupt_unfinished_runs
from novel_assistant.crypto import derive_fernet, load_or_create_encryption_key
from novel_assistant.database import Base, ensure_schema, make_engine, make_session_factory, session_dependency
from novel_assistant.routers import auth, health, llm, novels, templates
from novel_assistant.routers.novels import purge_pending_deletions
from novel_assistant.rate_limit import (
    REGISTER_MAX_ATTEMPTS,
    REGISTER_WINDOW_SECONDS,
    SqliteRateLimiter,
)
from novel_assistant.storage import ensure_data_layout, load_or_create_jwt_secret
from novel_assistant.stream_bus import StreamBroker
from novel_assistant import models as _models  # noqa: F401  确保建表时注册全部模型

WEB_DIR = Path(__file__).resolve().parent / "web"


def create_app() -> FastAPI:
    settings = Settings()
    data_dir = settings.resolved_data_dir()
    ensure_data_layout(data_dir)
    if settings.is_production():
        # 只判空不够：示例里的占位串也能通过，这里额外要求长度并拒绝已知占位串。
        settings.validate_production_secrets()
    settings.jwt_secret = load_or_create_jwt_secret(data_dir, settings.jwt_secret)
    settings.encryption_key = load_or_create_encryption_key(data_dir, settings.encryption_key)
    # 启动时把上次进程没跑完、仍是 running 的对话标成已中断，页面提示重新发送。
    interrupt_unfinished_runs(data_dir)

    engine = make_engine(data_dir / "app.db")
    Base.metadata.create_all(engine)
    ensure_schema(engine)
    session_factory = make_session_factory(engine)
    # 上次删除小说没删干净（文件删了但记录提交失败等）时，启动后重试一次。
    purge_pending_deletions(data_dir, session_factory)

    app = FastAPI(title="小说生成助手", version="0.1.0")
    app.state.settings = settings
    app.state.engine = engine
    app.state.fernet = derive_fernet(settings.encryption_key)
    app.state.get_db = session_dependency(session_factory)
    app.state.session_factory = session_factory
    app.state.login_limiter = SqliteRateLimiter(engine, "login")
    app.state.register_limiter = SqliteRateLimiter(
        engine,
        "register",
        max_failures=REGISTER_MAX_ATTEMPTS,
        window_seconds=REGISTER_WINDOW_SECONDS,
    )
    app.state.stream_broker = StreamBroker()

    if settings.is_production():
        # 生产环境每 6 小时检查一次 HTTPS 证书，续期失败（剩余不足 2 天）时写告警日志。
        watcher = CertWatcher(settings.cert_check_host, settings.cert_check_port)
        watcher.start()
        app.state.cert_watcher = watcher

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(novels.router)
    app.include_router(llm.router)
    app.include_router(templates.router)

    @app.get("/")
    def homepage() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/manifest.webmanifest")
    def manifest() -> FileResponse:
        return FileResponse(WEB_DIR / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js")
    def service_worker() -> FileResponse:
        return FileResponse(WEB_DIR / "sw.js", media_type="application/javascript")

    @app.get("/icon.svg")
    def icon() -> FileResponse:
        return FileResponse(WEB_DIR / "icon.svg", media_type="image/svg+xml")

    @app.get("/app.css")
    def styles() -> FileResponse:
        return FileResponse(WEB_DIR / "app.css", media_type="text/css")

    @app.get("/app.js")
    def script() -> FileResponse:
        return FileResponse(WEB_DIR / "app.js", media_type="application/javascript")

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app


app = create_app()
