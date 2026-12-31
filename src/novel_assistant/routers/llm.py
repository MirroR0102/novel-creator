from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from novel_assistant.crypto import encrypt_text, key_suffix, mask_api_key
from novel_assistant.deps import get_current_user, get_db
from novel_assistant.llm_client import LlmError, list_remote_models, resolve_runtime_config, test_chat
from novel_assistant.models import LlmSettings, User, utcnow
from novel_assistant.providers import PROVIDERS, get_provider
from novel_assistant.trial_llm import trial_enabled, trial_status, user_has_own_key
from novel_assistant.schemas import (
    LlmModelsRequest,
    LlmModelsResponse,
    LlmProviderPublic,
    LlmSettingsPublic,
    LlmSettingsUpdate,
    LlmTrialModeUpdate,
    LlmTestRequest,
)

router = APIRouter(prefix="/api/llm", tags=["llm"])


def _raise_llm(error: LlmError) -> None:
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": error.code, "message": error.message},
    )


def _settings_public(row: LlmSettings | None, trial: dict | None = None) -> LlmSettingsPublic:
    extra = trial or {}
    if row is None:
        return LlmSettingsPublic(configured=False, **extra)
    return LlmSettingsPublic(
        configured=True,
        provider=row.provider,
        base_url=row.base_url,
        model=row.model,
        api_key_masked=mask_api_key(row.api_key_suffix),
        context_tier=getattr(row, "context_tier", "auto") or "auto",
        **extra,
    )


@router.get("/providers", response_model=list[LlmProviderPublic])
def list_providers(_current_user: User = Depends(get_current_user)) -> list[dict]:
    return PROVIDERS


@router.get("/settings", response_model=LlmSettingsPublic)
def get_settings(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LlmSettingsPublic:
    return _settings_public(
        db.get(LlmSettings, current_user.id),
        trial_status(db, request.app.state.fernet, current_user.id),
    )


@router.post("/models", response_model=LlmModelsResponse)
def list_models(
    payload: LlmModelsRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LlmModelsResponse:
    saved = db.get(LlmSettings, current_user.id)
    try:
        provider, api_key, base_url, _model = resolve_runtime_config(
            provider=payload.provider,
            api_key=payload.api_key,
            base_url=payload.base_url,
            model=None,
            saved=saved,
            fernet=request.app.state.fernet,
            allow_saved_key=True,
        )
        try:
            models = list_remote_models(base_url, api_key)
            return LlmModelsResponse(models=models, source="remote")
        except LlmError as exc:
            builtin = list(get_provider(provider)["models"]) if get_provider(provider) else []
            if exc.code == "invalid_key" or not builtin:
                raise
            return LlmModelsResponse(models=builtin, source="builtin")
    except LlmError as exc:
        _raise_llm(exc)
    raise HTTPException(status_code=500, detail="无法获取模型列表")


@router.post("/test")
def test_settings(
    payload: LlmTestRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    saved = db.get(LlmSettings, current_user.id)
    try:
        _provider, api_key, base_url, model = resolve_runtime_config(
            provider=payload.provider,
            api_key=payload.api_key,
            base_url=payload.base_url,
            model=payload.model,
            saved=saved,
            fernet=request.app.state.fernet,
            allow_saved_key=True,
        )
        if not model:
            raise LlmError("invalid_model", "请选择或填写模型名")
        test_chat(base_url, api_key, model)
    except LlmError as exc:
        _raise_llm(exc)
    return {"status": "ok", "message": "连通测试成功"}


@router.put("/settings", response_model=LlmSettingsPublic)
def save_settings(
    payload: LlmSettingsUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LlmSettingsPublic:
    saved = db.get(LlmSettings, current_user.id)
    try:
        # Key 留空且之前保存过时沿用已存的 Key，但仍然先做连通测试再写入。
        provider, api_key, base_url, model = resolve_runtime_config(
            provider=payload.provider,
            api_key=payload.api_key,
            base_url=payload.base_url,
            model=payload.model,
            saved=saved,
            fernet=request.app.state.fernet,
            allow_saved_key=True,
        )
        test_chat(base_url, api_key, model)
    except LlmError as exc:
        _raise_llm(exc)

    encrypted = encrypt_text(request.app.state.fernet, api_key)
    suffix = key_suffix(api_key)
    if saved is None:
        saved = LlmSettings(
            user_id=current_user.id,
            provider=provider,
            base_url=base_url,
            model=model,
            api_key_encrypted=encrypted,
            api_key_suffix=suffix,
            context_tier=payload.context_tier or "auto",
            model_source="own",
        )
        db.add(saved)
    else:
        saved.provider = provider
        saved.base_url = base_url
        saved.model = model
        saved.api_key_encrypted = encrypted
        saved.api_key_suffix = suffix
        if payload.context_tier is not None:
            saved.context_tier = payload.context_tier
        # 保存自己的 Key 表示改用自己的模型。
        saved.prefer_trial = False
        saved.model_source = "own"
        saved.updated_at = utcnow()
    db.commit()
    db.refresh(saved)
    return _settings_public(saved, trial_status(db, request.app.state.fernet, current_user.id))


@router.put("/trial-mode", response_model=LlmSettingsPublic)
def set_trial_mode(
    payload: LlmTrialModeUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LlmSettingsPublic:
    saved = db.get(LlmSettings, current_user.id)
    if payload.use_trial:
        if not trial_enabled():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "trial_unavailable", "message": "服务器试用模型暂不可用"},
            )
        if saved is not None:
            saved.prefer_trial = True
            saved.model_source = "trial"
            saved.updated_at = utcnow()
            db.commit()
            db.refresh(saved)
    else:
        if not user_has_own_key(db, request.app.state.fernet, current_user.id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "own_key_required", "message": "请先保存自己的 API Key"},
            )
        if saved is not None:
            saved.prefer_trial = False
            saved.model_source = "own"
            saved.updated_at = utcnow()
            db.commit()
            db.refresh(saved)
    return _settings_public(saved, trial_status(db, request.app.state.fernet, current_user.id))
