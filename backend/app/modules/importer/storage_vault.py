from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decrypt_bytes_at_rest, encrypt_bytes_at_rest
from app.db.models import SystemPolicyConfig, ValidationJob


def get_active_policy(db: Session) -> SystemPolicyConfig:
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
        db.refresh(policy)
    return policy


def store_original_xml_in_vault(
    db: Session,
    job_id: str,
    raw_bytes: bytes,
) -> Tuple[Optional[str], Optional[datetime]]:
    """
    Store raw XML bytes encrypted with AES-256-GCM outside public directories,
    or skip disk persistence when Zero-Storage mode is active.
    """
    policy = get_active_policy(db)
    if policy.zero_storage_mode:
        return None, None

    settings = get_settings()
    vault_dir = settings.encrypted_uploads_dir
    target_path = vault_dir / f"{job_id}.xml.enc"

    encrypted_blob = encrypt_bytes_at_rest(
        raw_bytes,
        associated_data=f"job:{job_id}:original".encode("utf-8"),
    )
    target_path.write_bytes(encrypted_blob)

    expires_at = datetime.now(timezone.utc) + timedelta(days=max(policy.retention_days, 1))
    return str(target_path), expires_at


def store_suggested_xml_in_vault(
    db: Session,
    job_id: str,
    suggested_xml_bytes: bytes,
) -> Optional[str]:
    """Store suggested copy separately from the untouched original XML."""
    policy = get_active_policy(db)
    if policy.zero_storage_mode:
        return None

    settings = get_settings()
    vault_dir = settings.encrypted_uploads_dir
    target_path = vault_dir / f"{job_id}.suggested.enc"

    encrypted_blob = encrypt_bytes_at_rest(
        suggested_xml_bytes,
        associated_data=f"job:{job_id}:suggested".encode("utf-8"),
    )
    target_path.write_bytes(encrypted_blob)
    return str(target_path)


def retrieve_original_xml_from_vault(job: ValidationJob) -> bytes:
    if job.is_purged or not job.encrypted_file_path:
        raise FileNotFoundError(
            "O arquivo XML original não está mais armazenado (modo Zero-Storage ou expurgado pela política LGPD)."
        )
    path = Path(job.encrypted_file_path)
    if not path.exists():
        raise FileNotFoundError("Arquivo criptografado não localizado no cofre local.")

    encrypted_blob = path.read_bytes()
    return decrypt_bytes_at_rest(
        encrypted_blob,
        associated_data=f"job:{job.id}:original".encode("utf-8"),
    )


def retrieve_suggested_xml_from_vault(job: ValidationJob) -> bytes:
    if job.is_purged or not job.encrypted_suggested_xml_path:
        raise FileNotFoundError("Nenhuma cópia com sugestões de correção disponível para este registro.")
    path = Path(job.encrypted_suggested_xml_path)
    if not path.exists():
        raise FileNotFoundError("Cópia sugerida não localizada no cofre local.")

    encrypted_blob = path.read_bytes()
    return decrypt_bytes_at_rest(
        encrypted_blob,
        associated_data=f"job:{job.id}:suggested".encode("utf-8"),
    )


def purge_job_xml_files(job: ValidationJob) -> bool:
    """Securely delete encrypted XML blobs from disk while retaining anonymized audit metadata."""
    removed_any = False
    for attr in ("encrypted_file_path", "encrypted_suggested_xml_path"):
        raw_path = getattr(job, attr)
        if raw_path:
            p = Path(raw_path)
            if p.exists():
                p.unlink()
                removed_any = True
            setattr(job, attr, None)
    job.is_purged = True
    job.purged_at = datetime.now(timezone.utc)
    return removed_any


def stage_job_xml_deletion(job: ValidationJob) -> List[Tuple[Path, Path]]:
    """Atomically move encrypted blobs aside until the database deletion commits."""
    vault_root = get_settings().encrypted_uploads_dir.resolve()
    staged: List[Tuple[Path, Path]] = []
    try:
        for attr in ("encrypted_file_path", "encrypted_suggested_xml_path"):
            raw_path = getattr(job, attr)
            if not raw_path:
                continue
            source = Path(raw_path)
            if source.is_symlink():
                raise ValueError("A stored XML path cannot be a symbolic link.")
            source = source.resolve(strict=False)
            if source == vault_root or not source.is_relative_to(vault_root):
                raise ValueError("A stored XML path is outside the encrypted vault.")
            if not source.exists():
                continue

            tombstone = source.with_name(f".{source.name}.{uuid.uuid4().hex}.deleting")
            os.replace(source, tombstone)
            staged.append((source, tombstone))
    except (OSError, ValueError):
        restore_staged_job_xml_deletion(staged)
        raise
    return staged


def restore_staged_job_xml_deletion(staged: List[Tuple[Path, Path]]) -> None:
    for source, tombstone in reversed(staged):
        if tombstone.exists():
            if source.exists():
                raise FileExistsError(f"Cannot restore encrypted XML because the original path was recreated: {source}")
            os.replace(tombstone, source)


def finalize_staged_job_xml_deletion(staged: List[Tuple[Path, Path]]) -> None:
    for _, tombstone in staged:
        if tombstone.exists():
            tombstone.unlink()
