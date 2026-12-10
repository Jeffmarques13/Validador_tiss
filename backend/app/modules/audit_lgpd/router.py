from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.models import AuditLog, SystemPolicyConfig, User, ValidationJob
from app.db.session import get_db
from app.modules.audit_lgpd.service import record_audit_event
from app.modules.auth.dependencies import get_client_ip, require_roles
from app.modules.importer.storage_vault import get_active_policy, purge_job_xml_files

router = APIRouter(prefix="/api/audit-lgpd", tags=["Segurança, Auditoria e Conformidade LGPD"])


class PolicyRead(BaseModel):
    retention_days: int
    zero_storage_mode: bool
    max_upload_mb: int
    auto_purge_enabled: bool
    updated_at: datetime
    stored_xml_count: int
    purged_xml_count: int
    expired_pending_purge_count: int


class PolicyUpdateRequest(BaseModel):
    retention_days: int = Field(..., ge=1, le=3650)
    zero_storage_mode: bool
    max_upload_mb: int = Field(..., ge=1, le=200)
    auto_purge_enabled: bool = True


class AuditLogItemRead(BaseModel):
    id: str
    user_email: Optional[str] = None
    user_role: Optional[str] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    ip_address: Optional[str] = None
    status: str
    details_json: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class PaginatedAuditLogsResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[AuditLogItemRead]


@router.get("/policy", response_model=PolicyRead)
def get_lgpd_policy(
    _user: User = Depends(require_roles("ADMIN", "AUDITOR")),
    db: Session = Depends(get_db),
) -> PolicyRead:
    policy = get_active_policy(db)
    now = datetime.now(timezone.utc)
    stored_count = (
        db.query(ValidationJob)
        .filter(ValidationJob.is_purged.is_(False), ValidationJob.encrypted_file_path.isnot(None))
        .count()
    )
    purged_count = db.query(ValidationJob).filter(ValidationJob.is_purged.is_(True)).count()
    expired_count = (
        db.query(ValidationJob)
        .filter(
            ValidationJob.is_purged.is_(False),
            ValidationJob.retention_expires_at.isnot(None),
            ValidationJob.retention_expires_at <= now,
        )
        .count()
    )
    return PolicyRead(
        retention_days=policy.retention_days,
        zero_storage_mode=policy.zero_storage_mode,
        max_upload_mb=policy.max_upload_mb,
        auto_purge_enabled=policy.auto_purge_enabled,
        updated_at=policy.updated_at,
        stored_xml_count=stored_count,
        purged_xml_count=purged_count,
        expired_pending_purge_count=expired_count,
    )


@router.put("/policy", response_model=PolicyRead)
def update_lgpd_policy(
    payload: PolicyUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> PolicyRead:
    policy = get_active_policy(db)
    policy.retention_days = payload.retention_days
    policy.zero_storage_mode = payload.zero_storage_mode
    policy.max_upload_mb = payload.max_upload_mb
    policy.auto_purge_enabled = payload.auto_purge_enabled
    policy.updated_by_id = admin_user.id
    policy.updated_at = datetime.now(timezone.utc)

    record_audit_event(
        db,
        action="LGPD_POLICY_UPDATED",
        resource_type="SYSTEM_POLICY",
        resource_id="1",
        user=admin_user,
        ip_address=get_client_ip(request),
        details=payload.model_dump(),
        commit=False,
    )
    db.commit()
    return get_lgpd_policy(_user=admin_user, db=db)


@router.post("/purge-expired")
def purge_expired_xml_files(
    request: Request,
    admin_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Securely delete all encrypted XML payloads whose LGPD retention deadline has passed."""
    now = datetime.now(timezone.utc)
    expired_jobs = (
        db.query(ValidationJob)
        .filter(
            ValidationJob.is_purged.is_(False),
            ValidationJob.retention_expires_at.isnot(None),
            ValidationJob.retention_expires_at <= now,
        )
        .all()
    )
    purged_jobs = 0
    for job in expired_jobs:
        purge_job_xml_files(job)
        purged_jobs += 1

    record_audit_event(
        db,
        action="LGPD_EXPIRED_XML_PURGED",
        resource_type="VAULT",
        user=admin_user,
        ip_address=get_client_ip(request),
        details={"purged_jobs_count": purged_jobs},
        commit=False,
    )
    db.commit()
    return {
        "purged_jobs_count": purged_jobs,
        "message": f"{purged_jobs} arquivo(s) XML vencido(s) expurgado(s) com segurança.",
    }


@router.post("/purge-job/{job_id}")
def purge_single_job_xml(
    job_id: str,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR")),
    db: Session = Depends(get_db),
) -> dict:
    """On-demand LGPD purge of a specific XML payload while preserving anonymized report metadata."""
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validação não encontrada.")

    removed = purge_job_xml_files(job)
    record_audit_event(
        db,
        action="LGPD_JOB_XML_PURGED",
        resource_type="VALIDATION_JOB",
        resource_id=job.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={"filename": job.original_filename, "removed_from_disk": removed},
        commit=False,
    )
    db.commit()
    return {"message": "Arquivo XML original expurgado do cofre criptografado com sucesso."}


@router.get("/logs", response_model=PaginatedAuditLogsResponse)
def list_audit_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=200),
    action: Optional[str] = Query(None),
    user_email: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    _user: User = Depends(require_roles("ADMIN", "AUDITOR")),
    db: Session = Depends(get_db),
) -> PaginatedAuditLogsResponse:
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action.ilike(f"%{action.strip()}%"))
    if user_email:
        query = query.filter(AuditLog.user_email.ilike(f"%{user_email.strip()}%"))
    if status_filter:
        query = query.filter(AuditLog.status == status_filter)

    total = query.count()
    rows = (
        query.order_by(AuditLog.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return PaginatedAuditLogsResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[AuditLogItemRead.model_validate(r) for r in rows],
    )
