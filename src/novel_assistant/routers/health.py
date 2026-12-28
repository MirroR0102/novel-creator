from fastapi import APIRouter, Request

from novel_assistant.cert_status import get_certificate_status

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/system/certificate")
def certificate_status(request: Request) -> dict:
    settings = request.app.state.settings
    return get_certificate_status(settings.cert_check_host, settings.cert_check_port)
