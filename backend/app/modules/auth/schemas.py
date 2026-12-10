from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field

RoleType = Literal["ADMIN", "AUDITOR", "FATURISTA", "LEITOR"]

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}$")


def _validate_corporate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_RE.match(cleaned) or ".." in cleaned:
        raise ValueError("Informe um endereço de e-mail corporativo válido.")
    return cleaned


CorporateEmail = Annotated[str, AfterValidator(_validate_corporate_email)]


class LoginRequest(BaseModel):
    email: CorporateEmail
    password: str = Field(..., min_length=1, max_length=128)


class UserRead(BaseModel):
    id: str
    email: str
    full_name: str
    role: RoleType
    is_active: bool
    last_login_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserRead


class UserCreateRequest(BaseModel):
    email: CorporateEmail
    full_name: str = Field(..., min_length=2, max_length=255)
    password: str = Field(..., min_length=6, max_length=8, pattern=r"^\d{6,8}$")
    role: RoleType = "FATURISTA"


class UserUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=255)
    role: Optional[RoleType] = None
    is_active: Optional[bool] = None
    reset_password: Optional[str] = Field(None, min_length=6, max_length=8, pattern=r"^\d{6,8}$")


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=6, max_length=8, pattern=r"^\d{6,8}$")


class SessionRead(BaseModel):
    jti: str
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    created_at: datetime
    is_current: bool = False
