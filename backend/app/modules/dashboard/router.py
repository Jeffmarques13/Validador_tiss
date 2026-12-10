from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import (
    AnsUpdateCheckLog,
    AnsUpdatePackage,
    TissComponentVersion,
    TussTableMetadata,
    ValidationFinding,
    ValidationJob,
    User,
)
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard Principal"])


class RecentValidationItem(BaseModel):
    id: str
    original_filename: str
    detected_tiss_version: Optional[str] = None
    message_type: str
    guide_type: Optional[str] = None
    guides_count: int
    informed_total_value: Optional[Decimal] = None
    status: str
    critical_errors_count: int
    structural_errors_count: int
    warnings_count: int
    imported_at: datetime


class CategoryBreakdownItem(BaseModel):
    category: str
    count: int


class VersionBreakdownItem(BaseModel):
    version: str
    count: int


class DashboardSummaryResponse(BaseModel):
    total_xml_analyzed: int
    xml_approved: int
    xml_with_warnings: int
    xml_with_errors: int
    conformity_percentage: float
    total_guides_analyzed: int
    total_informed_value: Decimal
    latest_tiss_version: Optional[str] = None
    latest_tiss_competence: Optional[str] = None
    last_tuss_update_at: Optional[datetime] = None
    last_tuss_competence: Optional[str] = None
    active_tuss_terms_tables: int
    last_ans_check_at: Optional[datetime] = None
    last_ans_check_status: Optional[str] = None
    pending_ans_approvals: int
    findings_by_category: List[CategoryBreakdownItem]
    validations_by_version: List[VersionBreakdownItem]
    recent_validations: List[RecentValidationItem]


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardSummaryResponse:
    """Compute real operational indicators directly from the relational database."""
    base_query = db.query(ValidationJob)
    if current_user.role not in ("ADMIN", "AUDITOR"):
        base_query = base_query.filter(ValidationJob.created_by_id == current_user.id)

    total_xml = base_query.count()
    xml_approved = base_query.filter(ValidationJob.status == "APROVADO").count()
    xml_with_warnings = base_query.filter(ValidationJob.status == "APROVADO_COM_ALERTAS").count()
    xml_with_errors = base_query.filter(ValidationJob.status == "REPROVADO").count()

    if total_xml > 0:
        compliant_count = xml_approved + xml_with_warnings
        conformity_pct = round((compliant_count / total_xml) * 100.0, 2)
    else:
        conformity_pct = 0.0

    agg_query = db.query(
        func.coalesce(func.sum(ValidationJob.guides_count), 0),
        func.coalesce(func.sum(ValidationJob.informed_total_value), 0),
    )
    if current_user.role not in ("ADMIN", "AUDITOR"):
        agg_query = agg_query.filter(ValidationJob.created_by_id == current_user.id)
    total_guides_raw, total_value_raw = agg_query.one()

    latest_comm = (
        db.query(TissComponentVersion)
        .filter(
            TissComponentVersion.component == "COMUNICACAO",
            TissComponentVersion.status == "ACTIVE",
        )
        .order_by(TissComponentVersion.version_code.desc())
        .first()
    )

    latest_tuss = (
        db.query(TussTableMetadata)
        .filter(TussTableMetadata.is_active.is_(True))
        .order_by(TussTableMetadata.downloaded_at.desc())
        .first()
    )
    active_tuss_tables = (
        db.query(func.count(func.distinct(TussTableMetadata.table_code)))
        .filter(TussTableMetadata.is_active.is_(True))
        .scalar()
        or 0
    )

    last_ans_check = (
        db.query(AnsUpdateCheckLog)
        .order_by(AnsUpdateCheckLog.checked_at.desc())
        .first()
    )

    pending_approvals = (
        db.query(AnsUpdatePackage)
        .filter(AnsUpdatePackage.status == "PENDING_APPROVAL")
        .count()
    )

    cat_query = (
        db.query(ValidationFinding.category, func.count(ValidationFinding.id))
        .join(ValidationJob, ValidationFinding.job_id == ValidationJob.id)
        .filter(ValidationFinding.severity != "INFORMACAO")
    )
    if current_user.role not in ("ADMIN", "AUDITOR"):
        cat_query = cat_query.filter(ValidationJob.created_by_id == current_user.id)
    cat_rows = (
        cat_query.group_by(ValidationFinding.category)
        .order_by(func.count(ValidationFinding.id).desc())
        .all()
    )

    ver_query = db.query(
        func.coalesce(ValidationJob.detected_tiss_version, "Não identificada"),
        func.count(ValidationJob.id),
    )
    if current_user.role not in ("ADMIN", "AUDITOR"):
        ver_query = ver_query.filter(ValidationJob.created_by_id == current_user.id)
    ver_rows = (
        ver_query.group_by(ValidationJob.detected_tiss_version)
        .order_by(func.count(ValidationJob.id).desc())
        .all()
    )

    recent_rows = (
        base_query.order_by(ValidationJob.imported_at.desc())
        .limit(10)
        .all()
    )

    return DashboardSummaryResponse(
        total_xml_analyzed=total_xml,
        xml_approved=xml_approved,
        xml_with_warnings=xml_with_warnings,
        xml_with_errors=xml_with_errors,
        conformity_percentage=conformity_pct,
        total_guides_analyzed=int(total_guides_raw or 0),
        total_informed_value=Decimal(str(total_value_raw or "0.00")).quantize(Decimal("0.01")),
        latest_tiss_version=latest_comm.version_code if latest_comm else None,
        latest_tiss_competence=latest_comm.competence if latest_comm else None,
        last_tuss_update_at=latest_tuss.downloaded_at if latest_tuss else None,
        last_tuss_competence=latest_tuss.version_competence if latest_tuss else None,
        active_tuss_terms_tables=int(active_tuss_tables),
        last_ans_check_at=last_ans_check.checked_at if last_ans_check else None,
        last_ans_check_status=last_ans_check.status if last_ans_check else None,
        pending_ans_approvals=pending_approvals,
        findings_by_category=[
            CategoryBreakdownItem(category=cat, count=cnt) for cat, cnt in cat_rows
        ],
        validations_by_version=[
            VersionBreakdownItem(version=ver, count=cnt) for ver, cnt in ver_rows
        ],
        recent_validations=[
            RecentValidationItem(
                id=row.id,
                original_filename=row.original_filename,
                detected_tiss_version=row.detected_tiss_version,
                message_type=row.message_type,
                guide_type=row.guide_type,
                guides_count=row.guides_count,
                informed_total_value=row.informed_total_value,
                status=row.status,
                critical_errors_count=row.critical_errors_count,
                structural_errors_count=row.structural_errors_count,
                warnings_count=row.warnings_count,
                imported_at=row.imported_at,
            )
            for row in recent_rows
        ],
    )
