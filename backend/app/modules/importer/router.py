from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.security import compute_sha256
from app.db.models import (
    AnsOperator,
    CodeDivergenceAdjustment,
    User,
    ValidationBatch,
    ValidationFinding,
    ValidationGuideSummary,
    ValidationJob,
)
from app.db.session import get_db
from app.modules.audit_lgpd.service import record_audit_event
from app.modules.auth.dependencies import get_client_ip, get_current_user, require_roles
from app.modules.importer.schemas import (
    BatchUploadResponse,
    FindingRead,
    GuideSummaryRead,
    PaginatedValidationsResponse,
    ValidationJobDetailRead,
    ValidationJobSummaryRead,
    XmlContentResponse,
)
from app.modules.importer.storage_vault import (
    get_active_policy,
    retrieve_original_xml_from_vault,
    retrieve_suggested_xml_from_vault,
    finalize_staged_job_xml_deletion,
    restore_staged_job_xml_deletion,
    stage_job_xml_deletion,
    store_original_xml_in_vault,
    store_suggested_xml_in_vault,
)
from app.modules.importer.zip_security import ZipSecurityError, extract_xml_files_from_zip
from app.modules.validator_engine.orchestrator import run_validation_pipeline
from app.modules.validator_engine.parser import decode_xml_bytes

router = APIRouter(prefix="/api/validations", tags=["Importação e Validação XML TISS"])


def _sanitize_filename(filename: Optional[str]) -> str:
    if not filename:
        return "arquivo_tiss.xml"
    base = os.path.basename(filename.replace("\\", "/")).strip()
    cleaned = "".join(ch for ch in base if ch.isalnum() or ch in ("-", "_", ".", " "))
    return cleaned[:240] or "arquivo_tiss.xml"


def _can_access_job(user: User, job: ValidationJob) -> bool:
    if user.role in ("ADMIN", "AUDITOR"):
        return True
    return job.created_by_id == user.id


def _operator_registration_number(job: ValidationJob) -> Optional[str]:
    for identifier in (job.receiver_identifier, job.sender_identifier):
        if not identifier:
            continue
        prefix, separator, value = identifier.partition(":")
        if separator and prefix.casefold() == "registroans" and value.isdigit():
            return value
    return None


def _operator_details_for_jobs(
    db: Session,
    jobs: List[ValidationJob],
) -> dict[str, tuple[Optional[str], Optional[str]]]:
    registrations = {
        registration
        for job in jobs
        if (registration := _operator_registration_number(job)) is not None
    }
    if not registrations:
        return {job.id: (None, None) for job in jobs}

    operators = (
        db.query(AnsOperator)
        .filter(AnsOperator.registration_number.in_(registrations))
        .all()
    )
    names = {operator.registration_number: operator.display_name for operator in operators}
    return {
        job.id: (
            registration := _operator_registration_number(job),
            names.get(registration) if registration else None,
        )
        for job in jobs
    }


def _to_job_summary(
    job: ValidationJob,
    operator_registration_number: Optional[str] = None,
    operator_name: Optional[str] = None,
) -> ValidationJobSummaryRead:
    return ValidationJobSummaryRead(
        id=job.id,
        batch_id=job.batch_id,
        operator_registration_number=operator_registration_number,
        operator_name=operator_name,
        original_filename=job.original_filename,
        file_size_bytes=job.file_size_bytes,
        file_sha256=job.file_sha256,
        encoding_detected=job.encoding_detected,
        is_purged=job.is_purged,
        detected_tiss_version=job.detected_tiss_version,
        schema_version_used=job.schema_version_used,
        tuss_competence_used=job.tuss_competence_used,
        message_type=job.message_type,
        guide_type=job.guide_type,
        lot_number=job.lot_number,
        guides_count=job.guides_count,
        informed_total_value=job.informed_total_value,
        calculated_total_value=job.calculated_total_value,
        status=job.status,
        all_checks_executed=job.all_checks_executed,
        critical_errors_count=job.critical_errors_count,
        structural_errors_count=job.structural_errors_count,
        warnings_count=job.warnings_count,
        infos_count=job.infos_count,
        imported_at=job.imported_at,
    )


def _process_single_xml_entry(
    *,
    db: Session,
    user: User,
    batch_id: str,
    filename: str,
    raw_bytes: bytes,
    max_file_bytes: int,
) -> ValidationJob:
    safe_name = _sanitize_filename(filename)
    job_id = str(uuid.uuid4())
    file_hash = compute_sha256(raw_bytes)

    outcome = run_validation_pipeline(
        raw_bytes,
        db=db,
        max_size_bytes=max_file_bytes,
    )

    enc_path, expires_at = store_original_xml_in_vault(db, job_id, raw_bytes)
    suggested_enc_path: Optional[str] = None
    if outcome.suggested_xml_bytes:
        suggested_enc_path = store_suggested_xml_in_vault(db, job_id, outcome.suggested_xml_bytes)

    crit_cnt = sum(1 for f in outcome.findings if f.severity == "ERRO_CRITICO")
    struct_cnt = sum(1 for f in outcome.findings if f.severity == "ERRO_ESTRUTURAL")
    warn_cnt = sum(1 for f in outcome.findings if f.severity == "ALERTA")
    info_cnt = sum(1 for f in outcome.findings if f.severity == "INFORMACAO")

    now = datetime.now(timezone.utc)
    job = ValidationJob(
        id=job_id,
        batch_id=batch_id,
        created_by_id=user.id,
        original_filename=safe_name,
        file_size_bytes=len(raw_bytes),
        file_sha256=file_hash,
        encoding_detected=outcome.encoding_detected,
        encrypted_file_path=enc_path,
        is_purged=(enc_path is None),
        retention_expires_at=expires_at,
        detected_tiss_version=outcome.metadata.raw_version,
        schema_version_used=outcome.schema_version_used,
        tuss_competence_used=outcome.tuss_competence_used,
        message_type=outcome.metadata.message_type,
        guide_type=outcome.metadata.primary_guide_type,
        lot_number=outcome.metadata.lot_number,
        sender_identifier=outcome.metadata.sender_identifier,
        receiver_identifier=outcome.metadata.receiver_identifier,
        guides_count=outcome.metadata.guides_count,
        informed_total_value=outcome.metadata.informed_total_value,
        calculated_total_value=outcome.calculated_total_value,
        status=outcome.status,
        all_checks_executed=outcome.all_checks_executed,
        critical_errors_count=crit_cnt,
        structural_errors_count=struct_cnt,
        warnings_count=warn_cnt,
        infos_count=info_cnt,
        suggested_fixes_json=(
            json.dumps(outcome.suggested_changes_summary, ensure_ascii=False)
            if outcome.suggested_changes_summary
            else None
        ),
        encrypted_suggested_xml_path=suggested_enc_path,
        imported_at=now,
        completed_at=now,
    )
    db.add(job)
    db.flush()

    for g in outcome.guides:
        db.add(
            ValidationGuideSummary(
                job_id=job.id,
                guide_number=g.guide_number,
                operator_guide_number=g.operator_guide_number,
                guide_type=g.guide_type,
                beneficiary_card_masked=g.beneficiary_card_masked,
                execution_date=g.execution_date,
                procedures_count=g.procedures_count,
                informed_procedures_value=g.informed_procedures_value,
                informed_dailies_value=g.informed_dailies_value,
                informed_fees_value=g.informed_fees_value,
                informed_materials_value=g.informed_materials_value,
                informed_medications_value=g.informed_medications_value,
                informed_opme_value=g.informed_opme_value,
                informed_gases_value=g.informed_gases_value,
                informed_total_value=g.informed_total_value,
                calculated_total_value=g.calculated_total_value,
                has_divergence=g.has_divergence,
                findings_count=g.findings_count,
            )
        )

    for f in outcome.findings:
        db.add(
            ValidationFinding(
                job_id=job.id,
                code=f.code,
                category=f.category,
                severity=f.severity,
                guide_number=f.guide_number,
                field_name=f.field_name,
                xpath=f.xpath,
                xml_line=f.xml_line,
                xml_column=f.xml_column,
                rule_violated=f.rule_violated,
                description=f.description,
                explanation=f.explanation,
                suggested_fix=f.suggested_fix,
                normative_reference=f.normative_reference,
            )
        )

    for d in outcome.divergences:
        db.add(
            CodeDivergenceAdjustment(
                job_id=job.id,
                operator_ans_code=d.operator_ans_code,
                guide_number=d.guide_number,
                xml_line=d.xml_line,
                table_code=d.table_code,
                divergence_type=d.divergence_type,
                xml_code=d.xml_code,
                xml_description=d.xml_description,
                suggested_code=d.suggested_code,
                suggested_description=d.suggested_description,
                suggested_source=d.suggested_source,
                similarity_score=d.similarity_score,
                decision="PENDING",
                final_code=d.suggested_code or d.xml_code,
                final_description=d.suggested_description or d.xml_description,
            )
        )

    return job


@router.post("/upload", response_model=BatchUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_and_validate_xml_files(
    request: Request,
    files: List[UploadFile] = File(...),
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> BatchUploadResponse:
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Envie ao menos um arquivo XML ou pacote ZIP.",
        )

    policy = get_active_policy(db)
    max_file_bytes = max(policy.max_upload_mb, 1) * 1024 * 1024

    xml_entries: List[tuple[str, bytes]] = []
    has_zip = False

    for upload in files:
        safe_name = _sanitize_filename(upload.filename)
        ext = os.path.splitext(safe_name)[1].lower()
        if ext not in (".xml", ".zip"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Extensão '{ext or 'sem extensão'}' não permitida em '{safe_name}'. Envie apenas arquivos .xml ou .zip.",
            )

        raw = await upload.read(max_file_bytes + 1)
        if len(raw) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"O arquivo '{safe_name}' está vazio.",
            )
        if len(raw) > max_file_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"O arquivo '{safe_name}' excede o limite configurado de {policy.max_upload_mb} MB.",
            )

        if ext == ".zip":
            has_zip = True
            try:
                extracted = extract_xml_files_from_zip(
                    raw,
                    max_single_file_bytes=max_file_bytes,
                )
            except ZipSecurityError as exc:
                record_audit_event(
                    db,
                    action="XML_ZIP_UPLOAD_BLOCKED",
                    resource_type="UPLOAD",
                    user=current_user,
                    ip_address=get_client_ip(request),
                    status="BLOCKED",
                    details={"filename": safe_name, "code": exc.code, "reason": exc.message},
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"[{exc.code}] {exc.message}",
                ) from exc

            for entry in extracted:
                xml_entries.append((entry.filename, entry.raw_bytes))
        else:
            xml_entries.append((safe_name, raw))

    source_type = (
        "ZIP_ARCHIVE"
        if has_zip
        else ("MULTI_XML" if len(xml_entries) > 1 else "SINGLE_XML")
    )
    batch_label = (
        f"Importação {datetime.now(timezone.utc).strftime('%d/%m/%Y %H:%M:%S')} "
        f"({len(xml_entries)} arquivo(s))"
    )
    batch = ValidationBatch(
        created_by_id=current_user.id,
        batch_name=batch_label,
        source_type=source_type,
        total_files=len(xml_entries),
    )
    db.add(batch)
    db.flush()

    created_jobs: List[ValidationJob] = []
    for fname, raw_xml in xml_entries:
        job = _process_single_xml_entry(
            db=db,
            user=current_user,
            batch_id=batch.id,
            filename=fname,
            raw_bytes=raw_xml,
            max_file_bytes=max_file_bytes,
        )
        created_jobs.append(job)

    batch.approved_count = sum(1 for j in created_jobs if j.status == "APROVADO")
    batch.warning_count = sum(1 for j in created_jobs if j.status == "APROVADO_COM_ALERTAS")
    batch.rejected_count = sum(1 for j in created_jobs if j.status == "REPROVADO")
    db.commit()

    for j in created_jobs:
        db.refresh(j)

    record_audit_event(
        db,
        action="XML_BATCH_VALIDATED",
        resource_type="VALIDATION_BATCH",
        resource_id=batch.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "source_type": source_type,
            "total_files": batch.total_files,
            "approved": batch.approved_count,
            "warnings": batch.warning_count,
            "rejected": batch.rejected_count,
        },
    )

    operator_details = _operator_details_for_jobs(db, created_jobs)
    return BatchUploadResponse(
        batch_id=batch.id,
        batch_name=batch.batch_name,
        source_type=batch.source_type,
        total_files=batch.total_files,
        approved_count=batch.approved_count,
        warning_count=batch.warning_count,
        rejected_count=batch.rejected_count,
        jobs=[
            _to_job_summary(j, *operator_details[j.id])
            for j in created_jobs
        ],
    )


@router.get("", response_model=PaginatedValidationsResponse)
def list_validations(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: Optional[str] = Query(None, alias="status"),
    version: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedValidationsResponse:
    query = db.query(ValidationJob)
    if current_user.role not in ("ADMIN", "AUDITOR"):
        query = query.filter(ValidationJob.created_by_id == current_user.id)

    if status_filter:
        query = query.filter(ValidationJob.status == status_filter)
    if version:
        query = query.filter(ValidationJob.detected_tiss_version == version)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(
            (ValidationJob.original_filename.ilike(pattern))
            | (ValidationJob.lot_number.ilike(pattern))
            | (ValidationJob.message_type.ilike(pattern))
        )

    total = query.count()
    rows = (
        query.order_by(ValidationJob.imported_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    operator_details = _operator_details_for_jobs(db, rows)
    return PaginatedValidationsResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[
            _to_job_summary(r, *operator_details[r.id])
            for r in rows
        ],
    )


@router.get("/{job_id}", response_model=ValidationJobDetailRead)
def get_validation_detail(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ValidationJobDetailRead:
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validação não encontrada.")
    if not _can_access_job(current_user, job):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso negado a esta validação.")

    severity_rank = {
        "ERRO_CRITICO": 0,
        "ERRO_ESTRUTURAL": 1,
        "ALERTA": 2,
        "INFORMACAO": 3,
    }
    sorted_findings = sorted(
        job.findings,
        key=lambda f: (severity_rank.get(f.severity, 9), f.xml_line or 999999),
    )

    suggested_fixes = []
    if job.suggested_fixes_json:
        try:
            suggested_fixes = json.loads(job.suggested_fixes_json)
        except ValueError:
            suggested_fixes = []

    operator_registration_number, operator_name = _operator_details_for_jobs(db, [job])[job.id]
    summary = _to_job_summary(job, operator_registration_number, operator_name)
    return ValidationJobDetailRead(
        **summary.model_dump(),
        retention_expires_at=job.retention_expires_at,
        sender_identifier=job.sender_identifier,
        receiver_identifier=job.receiver_identifier,
        completed_at=job.completed_at,
        has_suggested_copy=bool(job.encrypted_suggested_xml_path and not job.is_purged),
        suggested_fixes=suggested_fixes,
        guides=[GuideSummaryRead.model_validate(g) for g in job.guides],
        findings=[FindingRead.model_validate(f) for f in sorted_findings],
    )


@router.delete("/{job_id}")
def delete_validation(
    job_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validação não encontrada.")
    if not _can_access_job(current_user, job):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso negado a esta validação.")

    try:
        staged_files = stage_job_xml_deletion(job)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A exclusão foi cancelada porque um arquivo associado não pertence ao cofre criptografado.",
        ) from exc

    try:
        batch = (
            db.query(ValidationBatch).filter(ValidationBatch.id == job.batch_id).first()
            if job.batch_id
            else None
        )
        record_audit_event(
            db,
            action="XML_VALIDATION_DELETED",
            resource_type="VALIDATION_JOB",
            resource_id=job.id,
            user=current_user,
            ip_address=get_client_ip(request),
            details={
                "file_sha256": job.file_sha256,
                "encrypted_files_removed": len(staged_files),
                "batch_id": job.batch_id,
            },
            commit=False,
        )
        db.delete(job)
        db.flush()

        if batch:
            remaining_jobs = db.query(ValidationJob).filter(ValidationJob.batch_id == batch.id).all()
            if not remaining_jobs:
                db.delete(batch)
            else:
                batch.total_files = len(remaining_jobs)
                batch.approved_count = sum(1 for item in remaining_jobs if item.status == "APROVADO")
                batch.warning_count = sum(
                    1 for item in remaining_jobs if item.status == "APROVADO_COM_ALERTAS"
                )
                batch.rejected_count = sum(1 for item in remaining_jobs if item.status == "REPROVADO")
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        restore_staged_job_xml_deletion(staged_files)
        raise

    finalize_staged_job_xml_deletion(staged_files)
    return {"deleted": True}


@router.get("/{job_id}/xml", response_model=XmlContentResponse)
def view_xml_content(
    job_id: str,
    request: Request,
    suggested: bool = Query(False, description="Visualizar cópia separada com sugestões de correção"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> XmlContentResponse:
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validação não encontrada.")
    if not _can_access_job(current_user, job):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso negado.")

    try:
        raw_bytes = (
            retrieve_suggested_xml_from_vault(job)
            if suggested
            else retrieve_original_xml_from_vault(job)
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    xml_text = decode_xml_bytes(raw_bytes, job.encoding_detected)
    lines_count = len(xml_text.splitlines())

    record_audit_event(
        db,
        action="XML_SUGGESTED_VIEWED" if suggested else "XML_ORIGINAL_VIEWED",
        resource_type="VALIDATION_JOB",
        resource_id=job.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={"filename": job.original_filename},
    )

    return XmlContentResponse(
        job_id=job.id,
        original_filename=job.original_filename,
        encoding=job.encoding_detected,
        total_lines=lines_count,
        xml_text=xml_text,
        is_suggested_copy=suggested,
    )


@router.get("/{job_id}/download-original")
def download_original_xml(
    job_id: str,
    request: Request,
    suggested: bool = Query(False, description="Baixar cópia separada com sugestões"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validação não encontrada.")
    if not _can_access_job(current_user, job):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso negado.")

    try:
        raw_bytes = (
            retrieve_suggested_xml_from_vault(job)
            if suggested
            else retrieve_original_xml_from_vault(job)
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    out_name = job.original_filename
    if suggested:
        stem, ext = os.path.splitext(out_name)
        out_name = f"{stem}_sugestao_copia{ext or '.xml'}"

    record_audit_event(
        db,
        action="XML_SUGGESTED_DOWNLOADED" if suggested else "XML_ORIGINAL_DOWNLOADED",
        resource_type="VALIDATION_JOB",
        resource_id=job.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={"filename": out_name, "sha256": job.file_sha256},
    )

    return Response(
        content=raw_bytes,
        media_type="application/xml",
        headers={
            "Content-Disposition": f'attachment; filename="{out_name}"',
        },
    )


@router.post("/{job_id}/revalidate", response_model=ValidationJobDetailRead)
def revalidate_existing_job(
    job_id: str,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> ValidationJobDetailRead:
    """Re-run the full validation pipeline over the untouched original XML using current catalogs."""
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validação não encontrada.")
    if not _can_access_job(current_user, job):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso negado.")

    try:
        raw_bytes = retrieve_original_xml_from_vault(job)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    policy = get_active_policy(db)
    max_file_bytes = max(policy.max_upload_mb, 1) * 1024 * 1024
    outcome = run_validation_pipeline(raw_bytes, db=db, max_size_bytes=max_file_bytes)

    previous_status = job.status
    db.query(ValidationFinding).filter(ValidationFinding.job_id == job.id).delete()
    db.query(ValidationGuideSummary).filter(ValidationGuideSummary.job_id == job.id).delete()
    db.query(CodeDivergenceAdjustment).filter(CodeDivergenceAdjustment.job_id == job.id).delete()

    crit_cnt = sum(1 for f in outcome.findings if f.severity == "ERRO_CRITICO")
    struct_cnt = sum(1 for f in outcome.findings if f.severity == "ERRO_ESTRUTURAL")
    warn_cnt = sum(1 for f in outcome.findings if f.severity == "ALERTA")
    info_cnt = sum(1 for f in outcome.findings if f.severity == "INFORMACAO")

    job.encoding_detected = outcome.encoding_detected
    job.detected_tiss_version = outcome.metadata.raw_version
    job.schema_version_used = outcome.schema_version_used
    job.tuss_competence_used = outcome.tuss_competence_used
    job.message_type = outcome.metadata.message_type
    job.guide_type = outcome.metadata.primary_guide_type
    job.lot_number = outcome.metadata.lot_number
    job.sender_identifier = outcome.metadata.sender_identifier
    job.receiver_identifier = outcome.metadata.receiver_identifier
    job.guides_count = outcome.metadata.guides_count
    job.informed_total_value = outcome.metadata.informed_total_value
    job.calculated_total_value = outcome.calculated_total_value
    job.status = outcome.status
    job.all_checks_executed = outcome.all_checks_executed
    job.critical_errors_count = crit_cnt
    job.structural_errors_count = struct_cnt
    job.warnings_count = warn_cnt
    job.infos_count = info_cnt
    job.completed_at = datetime.now(timezone.utc)

    for g in outcome.guides:
        db.add(
            ValidationGuideSummary(
                job_id=job.id,
                guide_number=g.guide_number,
                operator_guide_number=g.operator_guide_number,
                guide_type=g.guide_type,
                beneficiary_card_masked=g.beneficiary_card_masked,
                execution_date=g.execution_date,
                procedures_count=g.procedures_count,
                informed_procedures_value=g.informed_procedures_value,
                informed_dailies_value=g.informed_dailies_value,
                informed_fees_value=g.informed_fees_value,
                informed_materials_value=g.informed_materials_value,
                informed_medications_value=g.informed_medications_value,
                informed_opme_value=g.informed_opme_value,
                informed_gases_value=g.informed_gases_value,
                informed_total_value=g.informed_total_value,
                calculated_total_value=g.calculated_total_value,
                has_divergence=g.has_divergence,
                findings_count=g.findings_count,
            )
        )

    for f in outcome.findings:
        db.add(
            ValidationFinding(
                job_id=job.id,
                code=f.code,
                category=f.category,
                severity=f.severity,
                guide_number=f.guide_number,
                field_name=f.field_name,
                xpath=f.xpath,
                xml_line=f.xml_line,
                xml_column=f.xml_column,
                rule_violated=f.rule_violated,
                description=f.description,
                explanation=f.explanation,
                suggested_fix=f.suggested_fix,
                normative_reference=f.normative_reference,
            )
        )

    for d in outcome.divergences:
        db.add(
            CodeDivergenceAdjustment(
                job_id=job.id,
                operator_ans_code=d.operator_ans_code,
                guide_number=d.guide_number,
                xml_line=d.xml_line,
                table_code=d.table_code,
                divergence_type=d.divergence_type,
                xml_code=d.xml_code,
                xml_description=d.xml_description,
                suggested_code=d.suggested_code,
                suggested_description=d.suggested_description,
                suggested_source=d.suggested_source,
                similarity_score=d.similarity_score,
                decision="PENDING",
                final_code=d.suggested_code or d.xml_code,
                final_description=d.suggested_description or d.xml_description,
            )
        )

    db.flush()

    if job.batch_id:
        batch = db.query(ValidationBatch).filter(ValidationBatch.id == job.batch_id).first()
        if batch:
            batch_jobs = db.query(ValidationJob).filter(ValidationJob.batch_id == batch.id).all()
            batch.approved_count = sum(1 for j in batch_jobs if j.status == "APROVADO")
            batch.warning_count = sum(1 for j in batch_jobs if j.status == "APROVADO_COM_ALERTAS")
            batch.rejected_count = sum(1 for j in batch_jobs if j.status == "REPROVADO")

    record_audit_event(
        db,
        action="XML_JOB_REVALIDATED",
        resource_type="VALIDATION_JOB",
        resource_id=job.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "previous_status": previous_status,
            "new_status": job.status,
            "tuss_competence_used": job.tuss_competence_used,
            "schema_version_used": job.schema_version_used,
        },
        commit=False,
    )
    db.commit()
    db.refresh(job)

    return get_validation_detail(job_id=job.id, current_user=current_user, db=db)
