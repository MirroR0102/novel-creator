import uvicorn

from novel_assistant.config import Settings


def main() -> None:
    settings = Settings()
    uvicorn.run(
        "novel_assistant.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )


if __name__ == "__main__":
    main()
