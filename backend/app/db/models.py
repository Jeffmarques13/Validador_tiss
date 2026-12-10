from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="FATURISTA", index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    sessions: Mapped[List["UserSession"]] = relationship(
        "UserSession", back_populates="user", cascade="all, delete-orphan"
    )


class UserSession(Base):
    __tablename__ = "user_sessions"

    jti: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True, nullable=False)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    user: Mapped["User"] = relationship("User", back_populates="sessions")


class TissComponentVersion(Base):
    __tablename__ = "tiss_component_versions"
    __table_args__ = (
        Index("ix_tiss_comp_ver_status", "component", "version_code", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    component: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    competence: Mapped[str] = mapped_column(String(32), nullable=False)
    namespace_uri: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    root_xsd_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    schema_directory: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    published_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    implementation_deadline: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    downloaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    official_source_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE", index=True)
    approved_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class TissCompetence(Base):
    """Row of the official ANS 'Histórico das versões dos Componentes do Padrão TISS' table."""

    __tablename__ = "tiss_competences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    competence: Mapped[str] = mapped_column(String(16), nullable=False, unique=True, index=True)  # YYYY-MM
    competence_label: Mapped[str] = mapped_column(String(32), nullable=False)  # ex.: nov/2026
    published_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    implementation_deadline: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    organizational_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    content_structure_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    health_concepts_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    security_privacy_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    communication_versions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    official_source_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class AnsOperator(Base):
    __tablename__ = "ans_operators"

    registration_number: Mapped[str] = mapped_column(String(16), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class TussTableMetadata(Base):
    __tablename__ = "tuss_table_metadata"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    table_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    table_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    version_competence: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    published_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    downloaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    official_source_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    records_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class TussTerm(Base):
    __tablename__ = "tuss_terms"
    __table_args__ = (
        Index("ix_tuss_table_term", "table_code", "term_code"),
        Index("ix_tuss_term_validity", "term_code", "start_validity", "end_validity"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    table_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    term_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    start_validity: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_validity: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_implementation: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    competence_version: Mapped[str] = mapped_column(String(32), nullable=False)
    official_source: Mapped[str] = mapped_column(String(512), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ValidationBatch(Base):
    __tablename__ = "validation_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    created_by_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True, nullable=False)
    batch_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="SINGLE_XML")
    total_files: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approved_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    jobs: Mapped[List["ValidationJob"]] = relationship(
        "ValidationJob", back_populates="batch", cascade="all, delete-orphan"
    )


class ValidationJob(Base):
    __tablename__ = "validation_jobs"
    __table_args__ = (
        Index("ix_val_jobs_status_imported", "status", "imported_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    batch_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("validation_batches.id"), index=True, nullable=True
    )
    created_by_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    encoding_detected: Mapped[str] = mapped_column(String(32), nullable=False, default="UTF-8")
    encrypted_file_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    is_purged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    purged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    retention_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    detected_tiss_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    schema_version_used: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    tuss_competence_used: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    message_type: Mapped[str] = mapped_column(String(64), nullable=False, default="DESCONHECIDO", index=True)
    guide_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    lot_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    sender_identifier: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    receiver_identifier: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    guides_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    informed_total_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    calculated_total_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)

    status: Mapped[str] = mapped_column(String(32), nullable=False, default="REPROVADO", index=True)
    all_checks_executed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    critical_errors_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    structural_errors_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    infos_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    suggested_fixes_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    encrypted_suggested_xml_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)

    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    batch: Mapped[Optional["ValidationBatch"]] = relationship("ValidationBatch", back_populates="jobs")
    guides: Mapped[List["ValidationGuideSummary"]] = relationship(
        "ValidationGuideSummary", back_populates="job", cascade="all, delete-orphan"
    )
    findings: Mapped[List["ValidationFinding"]] = relationship(
        "ValidationFinding", back_populates="job", cascade="all, delete-orphan"
    )


class ValidationGuideSummary(Base):
    __tablename__ = "validation_guide_summaries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("validation_jobs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    guide_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    operator_guide_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    guide_type: Mapped[str] = mapped_column(String(64), nullable=False)
    beneficiary_card_masked: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    execution_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    procedures_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    informed_procedures_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))
    informed_dailies_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))
    informed_fees_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))
    informed_materials_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))
    informed_medications_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))
    informed_opme_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))
    informed_gases_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))
    informed_total_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))
    calculated_total_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0.00"))

    has_divergence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    findings_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    job: Mapped["ValidationJob"] = relationship("ValidationJob", back_populates="guides")


class ValidationFinding(Base):
    __tablename__ = "validation_findings"
    __table_args__ = (
        Index("ix_val_findings_job_sev", "job_id", "severity"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("validation_jobs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    guide_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    field_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    xpath: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    xml_line: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    xml_column: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    rule_violated: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_fix: Mapped[str] = mapped_column(Text, nullable=False)
    normative_reference: Mapped[str] = mapped_column(String(512), nullable=False)

    job: Mapped["ValidationJob"] = relationship("ValidationJob", back_populates="findings")


class AnsUpdateCheckLog(Base):
    __tablename__ = "ans_update_check_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)
    triggered_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    portal_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    http_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    discovered_competence: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    latest_communication_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    new_updates_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class AnsUpdatePackage(Base):
    __tablename__ = "ans_update_packages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    component: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    competence: Mapped[str] = mapped_column(String(64), nullable=False)
    version_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    published_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    implementation_deadline: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    downloaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    official_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    archive_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    staging_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    xsd_changes_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tuss_changes_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    compatibility_test_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    compatibility_report_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_APPROVAL", index=True)
    approved_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    previous_version_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_action_created", "action", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), index=True, nullable=True)
    user_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    user_role: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="SUCCESS")
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)


class SystemPolicyConfig(Base):
    __tablename__ = "system_policy_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    zero_storage_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_upload_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    auto_purge_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class CustomOperatorCode(Base):
    """Hospital-managed proprietary / contractual procedure, material, medication, or package codes."""

    __tablename__ = "custom_operator_codes"
    __table_args__ = (
        Index("ix_custom_op_lookup", "table_code", "code", "is_active"),
        Index("ix_custom_op_ans_lookup", "operator_ans_code", "table_code", "code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    operator_ans_code: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    table_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    start_validity: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_validity: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class OperatorSpreadsheetSource(Base):
    """Direct local/network folder or Excel/CSV file pointer read on-demand during XML validation."""

    __tablename__ = "operator_spreadsheet_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    operator_ans_code: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    default_table_code: Mapped[str] = mapped_column(String(16), nullable=False, default="*")
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="FILE")  # FILE | FOLDER
    sheet_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    header_row_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 1-based
    code_column: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    description_column: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    table_column: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    start_date_column: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    end_date_column: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class CodeDivergenceAdjustment(Base):
    """Detected Code x Description mismatch or missing/expired code suggestion for user review & ERP correction."""

    __tablename__ = "code_divergence_adjustments"
    __table_args__ = (
        Index("ix_adj_job_decision", "job_id", "decision"),
        Index("ix_adj_queue", "decision", "email_sent_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("validation_jobs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    operator_ans_code: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    guide_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    xml_line: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    table_code: Mapped[str] = mapped_column(String(16), nullable=False)
    divergence_type: Mapped[str] = mapped_column(String(32), nullable=False)  # DESCRIPTION_MISMATCH | CODE_NOT_FOUND | CODE_EXPIRED
    xml_code: Mapped[str] = mapped_column(String(32), nullable=False)
    xml_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_code: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    suggested_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_source: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    similarity_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING", index=True)  # PENDING | ACCEPTED | REJECTED
    final_code: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    final_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    justification: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decided_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    email_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    email_recipients: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class SmtpNotificationConfig(Base):
    """Corporate SMTP configuration for sending LGPD-safe ERP code correction requests."""

    __tablename__ = "smtp_notification_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    smtp_host: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False, default=587)
    use_tls: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    username: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    encrypted_password: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sender_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    default_recipients: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    default_subject_prefix: Mapped[str] = mapped_column(
        String(128), nullable=False, default="[Validador TISS] Solicitação de Correção de Códigos no ERP"
    )
    updated_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
