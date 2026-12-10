from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.db.models import SystemPolicyConfig, User, UserSession
from app.db.session import get_db
from app.modules.audit_lgpd.service import record_audit_event
from app.modules.auth.dependencies import (
    get_client_ip,
    get_current_user,
    get_current_user_and_session,
    require_roles,
)
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    SessionRead,
    TokenResponse,
    UserCreateRequest,
    UserRead,
    UserUpdateRequest,
)

router = APIRouter(prefix="/api/auth", tags=["Autenticação e Controle de Acesso"])

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


def bootstrap_initial_data(db: Session) -> None:
    """Create initial Administrator account and LGPD Policy row if database is empty."""
    settings = get_settings()

    policy = db.query(SystemPolicyConfig).filter(SystemPolicyConfig.id == 1).first()
    if not policy:
        policy = SystemPolicyConfig(
            id=1,
            retention_days=settings.DEFAULT_RETENTION_DAYS,
            zero_storage_mode=settings.ZERO_STORAGE_MODE,
            max_upload_mb=settings.MAX_UPLOAD_FILE_SIZE_MB,
            auto_purge_enabled=True,
        )
        db.add(policy)
        db.commit()

    existing_count = db.query(User).count()
    if existing_count == 0:
        admin = User(
            email=settings.INITIAL_ADMIN_EMAIL.lower().strip(),
            full_name=settings.INITIAL_ADMIN_NAME,
            password_hash=hash_password(settings.INITIAL_ADMIN_PASSWORD),
            role="ADMIN",
            is_active=True,
        )
        db.add(admin)
        db.commit()
        db.refresh(admin)
        record_audit_event(
            db,
            action="SYSTEM_BOOTSTRAP_ADMIN",
            resource_type="USER",
            resource_id=admin.id,
            user=admin,
            details={"email": admin.email, "role": admin.role},
        )


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    ip = get_client_ip(request)
    email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == email).first()
    now = datetime.now(timezone.utc)

    if not user:
        record_audit_event(
            db,
            action="AUTH_LOGIN_FAILED",
            resource_type="AUTH",
            user_email=email,
            ip_address=ip,
            status="DENIED",
            details={"reason": "user_not_found"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciais inválidas.",
        )

    if not user.is_active:
        record_audit_event(
            db,
            action="AUTH_LOGIN_INACTIVE",
            resource_type="USER",
            resource_id=user.id,
            user=user,
            ip_address=ip,
            status="DENIED",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Conta desativada pelo administrador.",
        )

    if user.locked_until:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail="Conta temporariamente bloqueada por múltiplas tentativas inválidas. Aguarde 15 minutos.",
            )

    if not verify_password(payload.password, user.password_hash):
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        db.commit()
        record_audit_event(
            db,
            action="AUTH_LOGIN_FAILED",
            resource_type="USER",
            resource_id=user.id,
            user=user,
            ip_address=ip,
            status="DENIED",
            details={"failed_attempts": user.failed_login_attempts},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciais inválidas.",
        )

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now

    token, jti, expires_at = create_access_token(
        subject=user.id,
        role=user.role,
        email=user.email,
    )

    user_session = UserSession(
        jti=jti,
        user_id=user.id,
        ip_address=ip,
        user_agent=(request.headers.get("User-Agent") or "")[:500],
        expires_at=expires_at,
    )
    db.add(user_session)
    db.commit()
    db.refresh(user)

    record_audit_event(
        db,
        action="AUTH_LOGIN_SUCCESS",
        resource_type="SESSION",
        resource_id=jti,
        user=user,
        ip_address=ip,
    )

    return TokenResponse(
        access_token=token,
        expires_at=expires_at,
        user=UserRead.model_validate(user),
    )


@router.post("/logout")
def logout(
    request: Request,
    user_and_session: Tuple[User, UserSession] = Depends(get_current_user_and_session),
    db: Session = Depends(get_db),
):
    user, current_session = user_and_session
    current_session.revoked_at = datetime.now(timezone.utc)
    db.commit()

    record_audit_event(
        db,
        action="AUTH_LOGOUT",
        resource_type="SESSION",
        resource_id=current_session.jti,
        user=user,
        ip_address=get_client_ip(request),
    )
    return {"message": "Sessão encerrada com sucesso."}


@router.get("/me", response_model=UserRead)
def get_me(current_user: User = Depends(get_current_user)) -> UserRead:
    return UserRead.model_validate(current_user)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A senha atual informada está incorreta.",
        )

    valid, msg = validate_password_strength(payload.new_password)
    if not valid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

    current_user.password_hash = hash_password(payload.new_password)
    db.commit()

    record_audit_event(
        db,
        action="AUTH_PASSWORD_CHANGED",
        resource_type="USER",
        resource_id=current_user.id,
        user=current_user,
        ip_address=get_client_ip(request),
    )
    return {"message": "Senha atualizada com sucesso."}


@router.get("/sessions", response_model=List[SessionRead])
def list_my_sessions(
    user_and_session: Tuple[User, UserSession] = Depends(get_current_user_and_session),
    db: Session = Depends(get_db),
) -> List[SessionRead]:
    user, current_session = user_and_session
    rows = (
        db.query(UserSession)
        .filter(UserSession.user_id == user.id)
        .order_by(UserSession.created_at.desc())
        .limit(20)
        .all()
    )
    return [
        SessionRead(
            jti=row.jti,
            ip_address=row.ip_address,
            user_agent=row.user_agent,
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
            created_at=row.created_at,
            is_current=(row.jti == current_session.jti),
        )
        for row in rows
    ]


@router.delete("/sessions/{jti}")
def revoke_session(
    jti: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(UserSession).filter(UserSession.jti == jti)
    if current_user.role != "ADMIN":
        query = query.filter(UserSession.user_id == current_user.id)

    target = query.first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sessão não encontrada.")

    target.revoked_at = datetime.now(timezone.utc)
    db.commit()

    record_audit_event(
        db,
        action="AUTH_SESSION_REVOKED",
        resource_type="SESSION",
        resource_id=jti,
        user=current_user,
        ip_address=get_client_ip(request),
    )
    return {"message": "Sessão revogada com sucesso."}


@router.get("/users", response_model=List[UserRead])
def list_users(
    _user: User = Depends(require_roles("ADMIN", "AUDITOR")),
    db: Session = Depends(get_db),
) -> List[UserRead]:
    users = db.query(User).order_by(User.created_at.asc()).all()
    return [UserRead.model_validate(u) for u in users]


@router.post("/users", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> UserRead:
    email = payload.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe um usuário cadastrado com este e-mail.",
        )

    valid, msg = validate_password_strength(payload.password)
    if not valid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

    new_user = User(
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    record_audit_event(
        db,
        action="USER_CREATED",
        resource_type="USER",
        resource_id=new_user.id,
        user=admin_user,
        ip_address=get_client_ip(request),
        details={"created_email": new_user.email, "role": new_user.role},
    )
    return UserRead.model_validate(new_user)


@router.patch("/users/{user_id}", response_model=UserRead)
def update_user(
    user_id: str,
    payload: UserUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> UserRead:
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuário não encontrado.")

    if target.id == admin_user.id and payload.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Não é permitido desativar a própria conta administrativa em uso.",
        )

    changes = {}
    if payload.full_name is not None:
        target.full_name = payload.full_name.strip()
        changes["full_name"] = target.full_name
    if payload.role is not None:
        target.role = payload.role
        changes["role"] = target.role
    if payload.is_active is not None:
        target.is_active = payload.is_active
        changes["is_active"] = target.is_active
    if payload.reset_password is not None:
        valid, msg = validate_password_strength(payload.reset_password)
        if not valid:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
        target.password_hash = hash_password(payload.reset_password)
        target.failed_login_attempts = 0
        target.locked_until = None
        changes["password_reset"] = True

    db.commit()
    db.refresh(target)

    record_audit_event(
        db,
        action="USER_UPDATED",
        resource_type="USER",
        resource_id=target.id,
        user=admin_user,
        ip_address=get_client_ip(request),
        details=changes,
    )
    return UserRead.model_validate(target)
