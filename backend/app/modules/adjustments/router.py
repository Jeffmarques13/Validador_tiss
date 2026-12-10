from __future__ import annotations

import base64
import io
import json
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from lxml import etree
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import decrypt_bytes_at_rest, encrypt_bytes_at_rest
from app.db.models import (
    CodeDivergenceAdjustment,
    SmtpNotificationConfig,
    User,
    ValidationJob,
)
from app.db.session import get_db
from app.modules.audit_lgpd.service import record_audit_event
from app.modules.auth.dependencies import get_client_ip, get_current_user, require_roles
from app.modules.importer.storage_vault import (
    retrieve_original_xml_from_vault,
    store_suggested_xml_in_vault,
)
from app.modules.validator_engine.business_rules import compute_tiss_epilogue_md5
from app.modules.validator_engine.detector import (
    find_first_child_by_local,
    find_first_descendant_by_local,
    local_name,
)
from app.modules.validator_engine.parser import parse_xml_safely

router = APIRouter(prefix="/api/adjustments", tags=["Revisão Código × Descrição e Correções ERP"])

DIVERGENCE_LABELS = {
    "DESCRIPTION_MISMATCH": "Descrição divergente da tabela oficial",
    "CODE_NOT_FOUND": "Código não encontrado na tabela TUSS",
    "CODE_EXPIRED": "Código fora de vigência na data do atendimento",
}


class AdjustmentRead(BaseModel):
    id: str
    job_id: str
    job_filename: Optional[str] = None
    operator_ans_code: Optional[str] = None
    guide_number: Optional[str] = None
    xml_line: Optional[int] = None
    table_code: str
    divergence_type: str
    xml_code: str
    xml_description: Optional[str] = None
    suggested_code: Optional[str] = None
    suggested_description: Optional[str] = None
    suggested_source: Optional[str] = None
    similarity_score: int
    decision: str
    final_code: Optional[str] = None
    final_description: Optional[str] = None
    justification: Optional[str] = None
    decided_at: Optional[datetime] = None
    email_sent_at: Optional[datetime] = None
    email_recipients: Optional[str] = None
    created_at: datetime


class DecisionInput(BaseModel):
    id: str
    decision: Literal["ACCEPTED", "REJECTED", "PENDING"]
    final_code: Optional[str] = Field(None, max_length=32)
    final_description: Optional[str] = Field(None, max_length=500)
    justification: Optional[str] = Field(None, max_length=500)


class ApplyDecisionsRequest(BaseModel):
    decisions: List[DecisionInput]


class EmailSelectionRequest(BaseModel):
    adjustment_ids: Optional[List[str]] = None
    job_id: Optional[str] = None
    recipients: Optional[str] = None
    subject: Optional[str] = None
    extra_notes: Optional[str] = None
    mark_as_sent: bool = False


class SmtpConfigRead(BaseModel):
    enabled: bool
    smtp_host: str
    smtp_port: int
    use_tls: bool
    username: str
    has_password: bool
    sender_email: str
    default_recipients: str
    default_subject_prefix: str


class SmtpConfigUpdateRequest(BaseModel):
    enabled: bool = True
    smtp_host: str = Field(..., max_length=255)
    smtp_port: int = Field(587, ge=1, le=65535)
    use_tls: bool = True
    username: str = Field("", max_length=255)
    password: Optional[str] = Field(None, max_length=255)
    sender_email: str = Field(..., max_length=255)
    default_recipients: str = Field("", max_length=1024)
    default_subject_prefix: str = Field(
        "[Validador TISS] Solicitação de Correção de Códigos no ERP", max_length=128
    )


def _get_or_init_smtp(db: Session) -> SmtpNotificationConfig:
    cfg = db.query(SmtpNotificationConfig).filter(SmtpNotificationConfig.id == 1).first()
    if not cfg:
        cfg = SmtpNotificationConfig(id=1)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def _serialize_adj(row: CodeDivergenceAdjustment, filename: Optional[str] = None) -> AdjustmentRead:
    return AdjustmentRead(
        id=row.id,
        job_id=row.job_id,
        job_filename=filename,
        operator_ans_code=row.operator_ans_code,
        guide_number=row.guide_number,
        xml_line=row.xml_line,
        table_code=row.table_code,
        divergence_type=row.divergence_type,
        xml_code=row.xml_code,
        xml_description=row.xml_description,
        suggested_code=row.suggested_code,
        suggested_description=row.suggested_description,
        suggested_source=row.suggested_source,
        similarity_score=row.similarity_score,
        decision=row.decision,
        final_code=row.final_code,
        final_description=row.final_description,
        justification=row.justification,
        decided_at=row.decided_at,
        email_sent_at=row.email_sent_at,
        email_recipients=row.email_recipients,
        created_at=row.created_at,
    )


def _resolve_target_adjustments(
    db: Session,
    user: User,
    payload: EmailSelectionRequest,
) -> list[tuple[CodeDivergenceAdjustment, str]]:
    query = db.query(CodeDivergenceAdjustment, ValidationJob.original_filename).join(
        ValidationJob, CodeDivergenceAdjustment.job_id == ValidationJob.id
    )
    if user.role not in ("ADMIN", "AUDITOR"):
        query = query.filter(ValidationJob.created_by_id == user.id)

    if payload.adjustment_ids:
        query = query.filter(CodeDivergenceAdjustment.id.in_(payload.adjustment_ids))
    elif payload.job_id:
        query = query.filter(
            CodeDivergenceAdjustment.job_id == payload.job_id,
            CodeDivergenceAdjustment.decision == "ACCEPTED",
        )
    else:
        query = query.filter(
            CodeDivergenceAdjustment.decision == "ACCEPTED",
            CodeDivergenceAdjustment.email_sent_at.is_(None),
        )

    return query.order_by(CodeDivergenceAdjustment.created_at.asc()).all()


def _build_corrections_excel_bytes(rows: list[tuple[CodeDivergenceAdjustment, str]]) -> bytes:
    """Build LGPD-safe Excel (.xlsx) listing only code/description ERP corrections (zero patient PII)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Correcoes_ERP_TISS"

    headers = [
        "Arquivo XML (Referência)",
        "Registro ANS Operadora",
        "Tabela",
        "Tipo de Divergência",
        "Código Atual no ERP/XML",
        "Descrição Atual no XML",
        "Código Correto (Ajustado)",
        "Descrição Oficial / Ajustada",
        "Fonte Normativa",
        "Justificativa / Observação",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="047857", end_color="047857", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    # Deduplicate by (operator_ans, table_code, xml_code, final_code, final_desc) for clean ERP action list
    seen = set()
    for adj, fname in rows:
        key = (
            adj.operator_ans_code or "",
            adj.table_code,
            adj.xml_code,
            adj.final_code or adj.xml_code,
            adj.final_description or "",
        )
        if key in seen:
            continue
        seen.add(key)
        ws.append(
            [
                fname,
                adj.operator_ans_code or "Todas",
                adj.table_code,
                DIVERGENCE_LABELS.get(adj.divergence_type, adj.divergence_type),
                adj.xml_code,
                adj.xml_description or "",
                adj.final_code or adj.suggested_code or adj.xml_code,
                adj.final_description or adj.suggested_description or "",
                adj.suggested_source or "Revisão Manual",
                adj.justification or "",
            ]
        )

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 52)

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _build_email_content(
    rows: list[tuple[CodeDivergenceAdjustment, str]],
    *,
    subject_prefix: str,
    custom_subject: Optional[str] = None,
    extra_notes: Optional[str] = None,
    requester_name: str = "Equipe de Faturamento",
) -> tuple[str, str]:
    # Deduplicate code pairs for concise corporate email body
    unique_items: list[tuple[CodeDivergenceAdjustment, str]] = []
    seen = set()
    for adj, fname in rows:
        key = (adj.operator_ans_code or "", adj.table_code, adj.xml_code, adj.final_code or adj.xml_code)
        if key not in seen:
            seen.add(key)
            unique_items.append((adj, fname))

    subject = (
        custom_subject.strip()
        if custom_subject and custom_subject.strip()
        else f"{subject_prefix} — {len(unique_items)} código(s) para ajuste cadastral"
    )

    lines = [
        "Prezados(as),",
        "",
        "Durante a auditoria pré-envio no Validador XML TISS (ANS), foram identificadas e aprovadas as seguintes "
        "correções de códigos/descrições que precisam ser atualizadas no cadastro do sistema/ERP para evitar "
        "rejeições e glosas nos próximos lotes XML:",
        "",
    ]

    for idx, (adj, fname) in enumerate(unique_items, start=1):
        op = f"Operadora ANS {adj.operator_ans_code}" if adj.operator_ans_code else "Operadora não especificada"
        lines.append(
            f"{idx}. [{op} | Tabela {adj.table_code}] ({DIVERGENCE_LABELS.get(adj.divergence_type, adj.divergence_type)})"
        )
        lines.append(f"   • Atual no ERP/XML : {adj.xml_code} — {adj.xml_description or '(sem descrição)'}")
        lines.append(
            f"   • Ajuste Aprovado  : {adj.final_code or adj.suggested_code or adj.xml_code} — "
            f"{adj.final_description or adj.suggested_description or '(manter)'}"
        )
        if adj.suggested_source:
            lines.append(f"   • Referência       : {adj.suggested_source}")
        if adj.justification:
            lines.append(f"   • Observação       : {adj.justification}")
        lines.append(f"   • Lote de origem   : {fname}")
        lines.append("")

    if extra_notes and extra_notes.strip():
        lines.append("Observações adicionais:")
        lines.append(extra_notes.strip())
        lines.append("")

    lines.extend(
        [
            "Nota LGPD: Este e-mail contém exclusivamente códigos e descrições de tabelas assistenciais (nenhum dado pessoal ou clínico de paciente).",
            "",
            f"Atenciosamente,",
            f"{requester_name}",
            "Validador XML TISS – ANS",
        ]
    )
    return subject, "\n".join(lines)


def _generate_corrected_xml_copy(
    db: Session,
    job: ValidationJob,
    accepted_adjustments: List[CodeDivergenceAdjustment],
) -> bool:
    """Apply accepted code/description fixes onto a separate copy of the original XML and update MD5 epilogue hash."""
    if not accepted_adjustments or job.is_purged or not job.encrypted_file_path:
        return False
    try:
        raw_original = retrieve_original_xml_from_vault(job)
        doc = parse_xml_safely(raw_original)
    except Exception:
        return False

    by_line: dict[int, CodeDivergenceAdjustment] = {
        adj.xml_line: adj for adj in accepted_adjustments if adj.xml_line
    }
    by_pair: dict[tuple[str, str], CodeDivergenceAdjustment] = {
        (adj.table_code.lstrip("0") or "0", adj.xml_code): adj for adj in accepted_adjustments
    }

    applied_summary = []
    for el in doc.root.iter():
        if local_name(el) != "codigoProcedimento":
            continue
        parent = el.getparent()
        if parent is None:
            continue
        tab_el = find_first_child_by_local(parent, "codigoTabela")
        raw_tab = (tab_el.text or "").strip().lstrip("0") or "0" if tab_el is not None else ""
        raw_code = (el.text or "").strip()

        adj = by_line.get(el.sourceline or -1) or by_pair.get((raw_tab, raw_code))
        if not adj:
            continue

        new_code = (adj.final_code or adj.suggested_code or raw_code).strip()
        new_desc = (adj.final_description or adj.suggested_description or "").strip()

        changed = False
        if new_code and new_code != raw_code:
            el.text = new_code
            changed = True

        desc_el = find_first_child_by_local(parent, "descricaoProcedimento")
        if desc_el is not None and new_desc and (desc_el.text or "").strip() != new_desc:
            desc_el.text = new_desc[:150]
            changed = True

        if changed:
            applied_summary.append(
                {
                    "guide_number": adj.guide_number or "",
                    "table_code": adj.table_code,
                    "original_code": raw_code,
                    "new_code": new_code,
                    "new_description": new_desc,
                }
            )

    if not applied_summary:
        return False

    # Update epilogue MD5 hash on the separate corrected copy
    epilogo = find_first_child_by_local(doc.root, "epilogo")
    if epilogo is not None:
        hash_el = find_first_descendant_by_local(epilogo, "hash")
        if hash_el is not None:
            hash_el.text = compute_tiss_epilogue_md5(doc.root)

    corrected_bytes = etree.tostring(
        doc.root,
        xml_declaration=True,
        encoding=doc.declared_encoding or "UTF-8",
        pretty_print=False,
    )
    enc_path = store_suggested_xml_in_vault(db, job.id, corrected_bytes)
    if enc_path:
        job.encrypted_suggested_xml_path = enc_path
        job.suggested_fixes_json = json.dumps(applied_summary, ensure_ascii=False)
        return True
    return False


@router.get("/job/{job_id}", response_model=List[AdjustmentRead])
def list_job_adjustments(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[AdjustmentRead]:
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Validação não encontrada.")
    if current_user.role not in ("ADMIN", "AUDITOR") and job.created_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="Acesso negado.")

    rows = (
        db.query(CodeDivergenceAdjustment)
        .filter(CodeDivergenceAdjustment.job_id == job_id)
        .order_by(CodeDivergenceAdjustment.xml_line.asc())
        .all()
    )
    return [_serialize_adj(r, job.original_filename) for r in rows]


@router.get("/queue", response_model=List[AdjustmentRead])
def list_erp_correction_queue(
    decision: Optional[str] = Query("ACCEPTED"),
    only_unsent: bool = Query(True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[AdjustmentRead]:
    query = db.query(CodeDivergenceAdjustment, ValidationJob.original_filename).join(
        ValidationJob, CodeDivergenceAdjustment.job_id == ValidationJob.id
    )
    if current_user.role not in ("ADMIN", "AUDITOR"):
        query = query.filter(ValidationJob.created_by_id == current_user.id)
    if decision and decision != "ALL":
        query = query.filter(CodeDivergenceAdjustment.decision == decision)
    if only_unsent:
        query = query.filter(CodeDivergenceAdjustment.email_sent_at.is_(None))

    rows = query.order_by(CodeDivergenceAdjustment.created_at.desc()).limit(500).all()
    return [_serialize_adj(adj, fname) for adj, fname in rows]


@router.post("/job/{job_id}/apply")
def apply_job_decisions(
    job_id: str,
    payload: ApplyDecisionsRequest,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> dict:
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Validação não encontrada.")
    if current_user.role not in ("ADMIN", "AUDITOR") and job.created_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="Acesso negado.")

    now = datetime.now(timezone.utc)
    updated_count = 0
    for dec in payload.decisions:
        adj = (
            db.query(CodeDivergenceAdjustment)
            .filter(
                CodeDivergenceAdjustment.id == dec.id,
                CodeDivergenceAdjustment.job_id == job_id,
            )
            .first()
        )
        if not adj:
            continue
        adj.decision = dec.decision
        if dec.final_code is not None:
            adj.final_code = dec.final_code.strip() or adj.suggested_code or adj.xml_code
        if dec.final_description is not None:
            adj.final_description = dec.final_description.strip() or adj.suggested_description or adj.xml_description
        if dec.justification is not None:
            adj.justification = dec.justification.strip() or None
        adj.decided_by_id = current_user.id
        adj.decided_at = now
        updated_count += 1

    db.flush()

    accepted = (
        db.query(CodeDivergenceAdjustment)
        .filter(
            CodeDivergenceAdjustment.job_id == job_id,
            CodeDivergenceAdjustment.decision == "ACCEPTED",
        )
        .all()
    )
    copy_generated = _generate_corrected_xml_copy(db, job, accepted)

    record_audit_event(
        db,
        action="CODE_ADJUSTMENTS_DECIDED",
        resource_type="VALIDATION_JOB",
        resource_id=job.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "updated_count": updated_count,
            "accepted_count": len(accepted),
            "corrected_xml_copy_generated": copy_generated,
        },
        commit=False,
    )
    db.commit()

    return {
        "updated_count": updated_count,
        "accepted_count": len(accepted),
        "corrected_xml_copy_generated": copy_generated,
    }


@router.post("/export-excel")
def export_adjustments_excel(
    payload: EmailSelectionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    rows = _resolve_target_adjustments(db, current_user, payload)
    if not rows:
        raise HTTPException(
            status_code=400,
            detail="Nenhum ajuste aceito selecionado para exportar na planilha de correções.",
        )
    xlsx_bytes = _build_corrections_excel_bytes(rows)
    fname = f"correcoes_codigos_erp_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/email-draft")
def generate_email_draft(
    payload: EmailSelectionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    rows = _resolve_target_adjustments(db, current_user, payload)
    if not rows:
        raise HTTPException(
            status_code=400,
            detail="Nenhum ajuste aceito encontrado para montar o e-mail de correção.",
        )

    cfg = _get_or_init_smtp(db)
    recipients = (payload.recipients or cfg.default_recipients or "").strip()
    subject, body = _build_email_content(
        rows,
        subject_prefix=cfg.default_subject_prefix,
        custom_subject=payload.subject,
        extra_notes=payload.extra_notes,
        requester_name=current_user.full_name,
    )

    if payload.mark_as_sent:
        now = datetime.now(timezone.utc)
        for adj, _ in rows:
            adj.email_sent_at = now
            adj.email_recipients = recipients or "Outlook / Manual"
        record_audit_event(
            db,
            action="ERP_CORRECTION_EMAIL_MARKED_SENT",
            resource_type="ADJUSTMENTS",
            user=current_user,
            ip_address=get_client_ip(request),
            details={"items_count": len(rows), "recipients": recipients},
            commit=False,
        )
        db.commit()

    return {
        "recipients": recipients,
        "subject": subject,
        "body": body,
        "items_count": len(rows),
        "smtp_configured": bool(cfg.enabled and cfg.smtp_host and cfg.sender_email),
    }


@router.post("/send-email")
def send_correction_email_smtp(
    payload: EmailSelectionRequest,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> dict:
    cfg = _get_or_init_smtp(db)
    if not cfg.enabled or not cfg.smtp_host or not cfg.sender_email:
        raise HTTPException(
            status_code=400,
            detail=(
                "Servidor SMTP corporativo ainda não configurado. "
                "Configure em 'Correções ERP & E-mail → Configurar SMTP' ou use o botão 'Abrir no Outlook / Copiar E-mail'."
            ),
        )

    recipients_raw = (payload.recipients or cfg.default_recipients or "").strip()
    recipient_list = [r.strip() for r in recipients_raw.replace(";", ",").split(",") if r.strip()]
    if not recipient_list:
        raise HTTPException(status_code=400, detail="Informe pelo menos um e-mail destinatário.")

    rows = _resolve_target_adjustments(db, current_user, payload)
    if not rows:
        raise HTTPException(status_code=400, detail="Nenhum ajuste aceito selecionado para envio.")

    subject, body = _build_email_content(
        rows,
        subject_prefix=cfg.default_subject_prefix,
        custom_subject=payload.subject,
        extra_notes=payload.extra_notes,
        requester_name=current_user.full_name,
    )
    xlsx_bytes = _build_corrections_excel_bytes(rows)
    fname = f"correcoes_codigos_erp_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')}.xlsx"

    msg = EmailMessage()
    msg["From"] = cfg.sender_email
    msg["To"] = ", ".join(recipient_list)
    msg["Subject"] = subject
    msg.set_content(body)
    msg.add_attachment(
        xlsx_bytes,
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=fname,
    )

    password = ""
    if cfg.encrypted_password:
        try:
            raw_blob = base64.b64decode(cfg.encrypted_password.encode("ascii"))
            password = decrypt_bytes_at_rest(raw_blob, associated_data=b"smtp-secret").decode("utf-8")
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Erro ao descriptografar credencial SMTP.") from exc

    try:
        if cfg.smtp_port == 465 and not cfg.use_tls:
            with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=20) as server:
                if cfg.username:
                    server.login(cfg.username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=20) as server:
                if cfg.use_tls:
                    server.starttls()
                if cfg.username:
                    server.login(cfg.username, password)
                server.send_message(msg)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Falha ao enviar e-mail via SMTP ({cfg.smtp_host}:{cfg.smtp_port}): {exc}",
        ) from exc

    now = datetime.now(timezone.utc)
    rec_joined = ", ".join(recipient_list)
    for adj, _ in rows:
        adj.email_sent_at = now
        adj.email_recipients = rec_joined

    record_audit_event(
        db,
        action="ERP_CORRECTION_EMAIL_SENT_SMTP",
        resource_type="ADJUSTMENTS",
        user=current_user,
        ip_address=get_client_ip(request),
        details={"recipients": rec_joined, "items_count": len(rows), "attachment": fname},
        commit=False,
    )
    db.commit()

    return {
        "sent": True,
        "recipients": rec_joined,
        "items_count": len(rows),
        "message": f"E-mail enviado com sucesso para {rec_joined} com a planilha '{fname}' em anexo.",
    }


@router.get("/smtp-config", response_model=SmtpConfigRead)
def get_smtp_config(
    _user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> SmtpConfigRead:
    cfg = _get_or_init_smtp(db)
    return SmtpConfigRead(
        enabled=cfg.enabled,
        smtp_host=cfg.smtp_host,
        smtp_port=cfg.smtp_port,
        use_tls=cfg.use_tls,
        username=cfg.username,
        has_password=bool(cfg.encrypted_password),
        sender_email=cfg.sender_email,
        default_recipients=cfg.default_recipients,
        default_subject_prefix=cfg.default_subject_prefix,
    )


@router.put("/smtp-config", response_model=SmtpConfigRead)
def update_smtp_config(
    payload: SmtpConfigUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> SmtpConfigRead:
    cfg = _get_or_init_smtp(db)
    cfg.enabled = payload.enabled
    cfg.smtp_host = payload.smtp_host.strip()
    cfg.smtp_port = payload.smtp_port
    cfg.use_tls = payload.use_tls
    cfg.username = payload.username.strip()
    if payload.password is not None and payload.password != "":
        enc = encrypt_bytes_at_rest(payload.password.encode("utf-8"), associated_data=b"smtp-secret")
        cfg.encrypted_password = base64.b64encode(enc).decode("ascii")
    cfg.sender_email = payload.sender_email.strip()
    cfg.default_recipients = payload.default_recipients.strip()
    cfg.default_subject_prefix = payload.default_subject_prefix.strip()
    cfg.updated_by_id = admin_user.id
    cfg.updated_at = datetime.now(timezone.utc)

    record_audit_event(
        db,
        action="SMTP_CONFIG_UPDATED",
        resource_type="SMTP_CONFIG",
        resource_id="1",
        user=admin_user,
        ip_address=get_client_ip(request),
        details={"enabled": cfg.enabled, "smtp_host": cfg.smtp_host, "smtp_port": cfg.smtp_port},
        commit=False,
    )
    db.commit()
    return get_smtp_config(_user=admin_user, db=db)
