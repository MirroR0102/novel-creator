from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from novel_assistant.deps import get_current_user, get_db
from novel_assistant.models import User
from novel_assistant.rate_limit import LoginRateLimiter
from novel_assistant.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserPublic,
)
from novel_assistant.security import create_access_token, hash_password, verify_password
from novel_assistant.storage import ensure_user_dir

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    """取真实客户端 IP；线上经 Nginx 反代，优先用 X-Real-IP / X-Forwarded-For。"""
    real_ip = (request.headers.get("x-real-ip") or "").strip()
    if real_ip:
        return real_ip
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def _login_key(request: Request, username: str) -> str:
    return f"{_client_ip(request)}|{username}"


@router.get("/config")
def public_config(request: Request) -> dict:
    """登录页要用的公开配置：是否还开放注册。"""
    return {"allow_registration": request.app.state.settings.allow_registration}


@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> User:
    if not request.app.state.settings.allow_registration:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="本站已关闭注册")
    username = payload.username.strip()
    if len(username) < 2 or len(username) > 32:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="用户名长度需在 2 到 32 个字符之间")
    limiter: LoginRateLimiter = request.app.state.register_limiter
    key = f"register|{_client_ip(request)}"
    retry_after = limiter.retry_after(key)
    if retry_after > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="注册过于频繁，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )
    existing = db.scalar(select(User).where(User.username == username))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名已存在")

    user = User(username=username, password_hash=hash_password(payload.password))
    db.add(user)
    limiter.record_failure(key)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名已存在") from None
    db.refresh(user)
    ensure_user_dir(request.app.state.settings.resolved_data_dir(), user.id)
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    username = payload.username.strip()
    limiter: LoginRateLimiter = request.app.state.login_limiter
    key = _login_key(request, username)
    retry_after = limiter.retry_after(key)
    if retry_after > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="登录失败次数过多，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )
    user = db.scalar(select(User).where(User.username == username))
    if user is None or not verify_password(payload.password, user.password_hash):
        limiter.record_failure(key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    limiter.reset(key)
    token = create_access_token(user.id, request.app.state.settings, user.password_hash)
    return TokenResponse(access_token=token)


@router.post("/change-password", response_model=TokenResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TokenResponse:
    limiter: LoginRateLimiter = request.app.state.login_limiter
    key = f"change-password|{current_user.id}"
    retry_after = limiter.retry_after(key)
    if retry_after > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="密码错误次数过多，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )
    if not verify_password(payload.current_password, current_user.password_hash):
        limiter.record_failure(key)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="当前密码不正确")
    limiter.reset(key)
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="新密码不能和当前密码相同")
    current_user.password_hash = hash_password(payload.new_password)
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    token = create_access_token(current_user.id, request.app.state.settings, current_user.password_hash)
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserPublic)
def me(current_user: User = Depends(get_current_user)) -> User:
    return current_user
