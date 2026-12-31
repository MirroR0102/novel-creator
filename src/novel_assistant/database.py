from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def make_engine(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
        # 后台生成线程在模型调用期间不再占用连接；这里再留一些余量，避免多对话并发时排队。
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    return engine


def ensure_schema(engine) -> None:
    """轻量兼容旧库：create_all 只建新表，不会给已有表补列。"""
    with engine.begin() as conn:
        columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(llm_settings)").fetchall()
        }
        if columns and "context_tier" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE llm_settings ADD COLUMN context_tier VARCHAR(16) NOT NULL DEFAULT 'auto'"
            )
        if columns and "prefer_trial" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE llm_settings ADD COLUMN prefer_trial BOOLEAN NOT NULL DEFAULT 0"
            )
        if columns and "model_source" not in columns:
            conn.exec_driver_sql(
                "ALTER TABLE llm_settings ADD COLUMN model_source VARCHAR(16) NOT NULL DEFAULT ''"
            )
        user_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(users)").fetchall()
        }
        if user_columns and "is_admin" not in user_columns:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT 0")
        published_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(published_agents)").fetchall()
        }
        if published_columns and "status" not in published_columns:
            conn.exec_driver_sql(
                "ALTER TABLE published_agents ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'approved'"
            )
        if published_columns and "auto_review_reason" not in published_columns:
            conn.exec_driver_sql(
                "ALTER TABLE published_agents ADD COLUMN auto_review_reason VARCHAR(500) NOT NULL DEFAULT ''"
            )
        if published_columns and "review_reason" not in published_columns:
            conn.exec_driver_sql(
                "ALTER TABLE published_agents ADD COLUMN review_reason VARCHAR(500) NOT NULL DEFAULT ''"
            )
        novel_columns = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(novels)").fetchall()
        }
        if novel_columns and "deletion_requested_at" not in novel_columns:
            conn.exec_driver_sql("ALTER TABLE novels ADD COLUMN deletion_requested_at DATETIME")


def make_session_factory(engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def session_dependency(session_factory: sessionmaker[Session]):
    def get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    return get_db
