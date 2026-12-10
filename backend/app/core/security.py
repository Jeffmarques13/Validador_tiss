from __future__ import annotations

import hashlib
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Tuple

import bcrypt
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

MAGIC_HEADER = b"TISSVAULT1"  # 10-byte versioned header for encrypted payloads


def hash_password(plain_password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(plain_password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            password_hash.encode("utf-8"),
        )
    except (ValueError, TypeError):
        return False


def validate_password_strength(password: str) -> Tuple[bool, str]:
    if len(password) < 10:
        return False, "A senha deve possuir no mínimo 10 caracteres."
    if not re.search(r"[A-Z]", password):
        return False, "A senha deve conter pelo menos uma letra maiúscula."
    if not re.search(r"[a-z]", password):
        return False, "A senha deve conter pelo menos uma letra minúscula."
    if not re.search(r"\d", password):
        return False, "A senha deve conter pelo menos um número."
    if not re.search(r"[^A-Za-z0-9]", password):
        return False, "A senha deve conter pelo menos um caractere especial."
    return True, ""


def create_access_token(
    subject: str,
    role: str,
    email: str,
    expires_delta: timedelta | None = None,
) -> Tuple[str, str, datetime]:
    """Create a signed JWT and return (token, jti, expires_at)."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    jti = str(uuid.uuid4())
    payload: Dict[str, Any] = {
        "sub": subject,
        "email": email,
        "role": role,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    encoded = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return encoded, jti, expire


def decode_access_token(token: str) -> Dict[str, Any]:
    settings = get_settings()
    return jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encrypt_bytes_at_rest(plaintext: bytes, associated_data: bytes = b"tiss-xml") -> bytes:
    """Encrypt sensitive XML payload using authenticated AES-256-GCM."""
    settings = get_settings()
    aesgcm = AESGCM(settings.get_aes_key())
    nonce = os.urandom(12)
    ciphertext = aesgcm.encrypt(nonce, plaintext, associated_data)
    return MAGIC_HEADER + nonce + ciphertext


def decrypt_bytes_at_rest(blob: bytes, associated_data: bytes = b"tiss-xml") -> bytes:
    """Decrypt and verify integrity of AES-256-GCM encrypted payload."""
    if not blob.startswith(MAGIC_HEADER) or len(blob) < len(MAGIC_HEADER) + 12 + 16:
        raise ValueError("Formato de arquivo criptografado inválido ou corrompido.")
    settings = get_settings()
    aesgcm = AESGCM(settings.get_aes_key())
    header_len = len(MAGIC_HEADER)
    nonce = blob[header_len : header_len + 12]
    ciphertext = blob[header_len + 12 :]
    return aesgcm.decrypt(nonce, ciphertext, associated_data)


def mask_sensitive_identifier(value: str | None) -> str | None:
    """Mask CPF, CNS, or beneficiary card numbers for LGPD-safe logging and summaries."""
    if not value:
        return None
    cleaned = re.sub(r"\s+", "", value)
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    return f"{cleaned[:2]}{'*' * (len(cleaned) - 4)}{cleaned[-2:]}"
