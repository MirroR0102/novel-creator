from fastapi import FastAPI

from novel_assistant.config import Settings
from novel_assistant.crypto import derive_fernet, load_or_create_encryption_key
from novel_assistant.database import Base, make_engine, make_session_factory, session_dependency
from novel_assistant.routers import auth, health, llm, novels
from novel_assistant.storage import ensure_data_layout, load_or_create_jwt_secret
from novel_assistant import models as _models  # noqa: F401  确保建表时注册全部模型


def create_app() -> FastAPI:
    settings = Settings()
    data_dir = settings.resolved_data_dir()
    ensure_data_layout(data_dir)
    settings.jwt_secret = load_or_create_jwt_secret(data_dir, settings.jwt_secret)
    settings.encryption_key = load_or_create_encryption_key(data_dir, settings.encryption_key)

    engine = make_engine(data_dir / "app.db")
    Base.metadata.create_all(engine)
    session_factory = make_session_factory(engine)

    app = FastAPI(title="小说生成助手", version="0.1.0")
    app.state.settings = settings
    app.state.engine = engine
    app.state.fernet = derive_fernet(settings.encryption_key)
    app.state.get_db = session_dependency(session_factory)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(novels.router)
    app.include_router(llm.router)
    return app


app = create_app()
