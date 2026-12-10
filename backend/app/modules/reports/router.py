from __future__ import annotations

import csv
import io
from typing import Literal
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.db.models import User, ValidationJob
from app.db.session import get_db
from app.modules.audit_lgpd.service import record_audit_event
from app.modules.auth.dependencies import get_client_ip, get_current_user

router = APIRouter(prefix="/api/reports", tags=["Relatórios"])

REPORT_COLUMNS = [
    "Código",
    "Severidade",
    "Categoria",
    "Regra",
    "Descrição",
    "Explicação",
    "Correção sugerida",
    "Referência normativa",
    "Guia",
    "Campo",
    "XPath",
    "Linha XML",
    "Coluna XML",
]
GUIDE_COLUMNS = [
    "Número da guia",
    "Guia da operadora",
    "Tipo",
    "Cartão do beneficiário (mascarado)",
    "Data de execução",
    "Procedimentos",
    "Valor informado",
    "Valor calculado",
    "Divergência",
    "Inconsistências",
]


def _can_access_job(user: User, job: ValidationJob) -> bool:
    return user.role in ("ADMIN", "AUDITOR") or job.created_by_id == user.id


def _safe_csv_text(value: object) -> str:
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def _finding_rows(job: ValidationJob) -> list[list[object]]:
    return [
        [
            f.code,
            f.severity,
            f.category,
            f.rule_violated,
            f.description,
            f.explanation,
            f.suggested_fix,
            f.normative_reference,
            f.guide_number,
            f.field_name,
            f.xpath,
            f.xml_line,
            f.xml_column,
        ]
        for f in job.findings
    ]


def _guide_rows(job: ValidationJob) -> list[list[object]]:
    return [
        [
            guide.guide_number,
            guide.operator_guide_number,
            guide.guide_type,
            guide.beneficiary_card_masked,
            guide.execution_date,
            guide.procedures_count,
            str(guide.informed_total_value),
            str(guide.calculated_total_value),
            "Sim" if guide.has_divergence else "Não",
            guide.findings_count,
        ]
        for guide in job.guides
    ]


def _build_csv(job: ValidationJob) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(["Relatório de validação XML TISS"])
    writer.writerow(["Arquivo", _safe_csv_text(job.original_filename)])
    writer.writerow(["Status", _safe_csv_text(job.status)])
    writer.writerow(["Versão TISS", _safe_csv_text(job.detected_tiss_version)])
    writer.writerow(["Schema XSD", _safe_csv_text(job.schema_version_used)])
    writer.writerow(["Competência TUSS", _safe_csv_text(job.tuss_competence_used)])
    writer.writerow(["Data de importação", job.imported_at.isoformat()])
    writer.writerow([])
    writer.writerow(["Guias"])
    writer.writerow(GUIDE_COLUMNS)
    for row in _guide_rows(job):
        writer.writerow([_safe_csv_text(value) if isinstance(value, str) else value for value in row])
    writer.writerow([])
    writer.writerow(["Inconsistências"])
    writer.writerow(REPORT_COLUMNS)
    for row in _finding_rows(job):
        writer.writerow([_safe_csv_text(value) if isinstance(value, str) else value for value in row])
    return output.getvalue().encode("utf-8-sig")


def _build_xlsx(job: ValidationJob) -> bytes:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Resumo"
    summary.append(["Relatório de validação XML TISS"])
    summary.append(["Arquivo", job.original_filename])
    summary.append(["Status", job.status])
    summary.append(["Versão TISS", job.detected_tiss_version or ""])
    summary.append(["Schema XSD", job.schema_version_used or ""])
    summary.append(["Competência TUSS", job.tuss_competence_used or ""])
    summary.append(["Tipo de mensagem", job.message_type])
    summary.append(["Número do lote", job.lot_number or ""])
    summary.append(["Guias", job.guides_count])
    summary.append(["Valor informado", str(job.informed_total_value) if job.informed_total_value is not None else ""])
    summary.append(["Valor calculado", str(job.calculated_total_value) if job.calculated_total_value is not None else ""])
    summary.append(["Importado em", job.imported_at.isoformat()])
    summary.freeze_panes = "A2"
    for row in summary.iter_rows():
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"

    findings = workbook.create_sheet("Inconsistências")
    findings.append(REPORT_COLUMNS)
    for row in _finding_rows(job):
        findings.append(["" if value is None else value for value in row])
    findings.freeze_panes = "A2"
    findings.auto_filter.ref = findings.dimensions
    for cell in findings[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1D4ED8")
    for row in findings.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    for column in findings.columns:
        column_letter = column[0].column_letter
        findings.column_dimensions[column_letter].width = min(
            max(max((len(str(cell.value or "")) for cell in column), default=10) + 2, 12),
            48,
        )

    guides = workbook.create_sheet("Guias")
    guides.append(GUIDE_COLUMNS)
    for row in _guide_rows(job):
        guides.append(["" if value is None else value for value in row])
    guides.freeze_panes = "A2"
    guides.auto_filter.ref = guides.dimensions
    for cell in guides[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1D4ED8")
    for row in guides.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    for column in guides.columns:
        column_letter = column[0].column_letter
        guides.column_dimensions[column_letter].width = min(
            max(max((len(str(cell.value or "")) for cell in column), default=10) + 2, 12),
            48,
        )

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def _build_pdf(job: ValidationJob) -> bytes:
    output = io.BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=f"Relatório TISS {job.id}",
    )
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize = 7
    body.leading = 9

    def paragraph(value: object) -> Paragraph:
        safe = escape("" if value is None else str(value)).replace("\n", "<br/>")
        return Paragraph(safe, body)

    story = [
        Paragraph("Relatório de validação XML TISS", styles["Title"]),
        Spacer(1, 5 * mm),
    ]
    summary_rows = [
        ["Arquivo", job.original_filename, "Status", job.status],
        ["Versão TISS", job.detected_tiss_version or "Não identificada", "Schema XSD", job.schema_version_used or "Não aplicado"],
        ["Mensagem", job.message_type, "Lote", job.lot_number or "—"],
        ["Guias", str(job.guides_count), "Importado em", job.imported_at.isoformat()],
        ["Valor informado", str(job.informed_total_value or "—"), "Valor calculado", str(job.calculated_total_value or "—")],
    ]
    story.append(
        Table(
            [[paragraph(cell) for cell in row] for row in summary_rows],
            colWidths=[30 * mm, 95 * mm, 30 * mm, 95 * mm],
            style=TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eff6ff")),
                    ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#eff6ff")),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            ),
        )
    )
    story.extend([Spacer(1, 5 * mm), Paragraph("Guias", styles["Heading2"])])
    guide_data = [[paragraph(header) for header in GUIDE_COLUMNS]]
    for row in _guide_rows(job):
        guide_data.append([paragraph(value) for value in row])
    if len(guide_data) == 1:
        guide_data.append([paragraph("Nenhuma guia identificada.")] + [paragraph("")] * (len(GUIDE_COLUMNS) - 1))
    guides_table = Table(guide_data, repeatRows=1, splitByRow=1)
    guides_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d4ed8")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("FONTSIZE", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.extend([guides_table, Spacer(1, 5 * mm), Paragraph("Inconsistências encontradas", styles["Heading2"])])

    table_data = [[paragraph(header) for header in REPORT_COLUMNS]]
    for row in _finding_rows(job):
        table_data.append([paragraph(value) for value in row])
    if len(table_data) == 1:
        table_data.append([paragraph("Nenhuma inconsistência registrada.")] + [paragraph("")] * (len(REPORT_COLUMNS) - 1))
    finding_table = Table(table_data, repeatRows=1, splitByRow=1)
    finding_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d4ed8")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(finding_table)
    document.build(story)
    return output.getvalue()


@router.get("/job/{job_id}")
def download_validation_report(
    job_id: str,
    request: Request,
    format: Literal["pdf", "xlsx", "csv"] = "pdf",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    job = db.query(ValidationJob).filter(ValidationJob.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validação não encontrada.")
    if not _can_access_job(current_user, job):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso negado a esta validação.")

    content_types = {
        "pdf": "application/pdf",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "csv": "text/csv; charset=utf-8",
    }
    builders = {"pdf": _build_pdf, "xlsx": _build_xlsx, "csv": _build_csv}
    content = builders[format](job)

    record_audit_event(
        db,
        action="VALIDATION_REPORT_DOWNLOADED",
        resource_type="VALIDATION_JOB",
        resource_id=job.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={"format": format},
    )
    return Response(
        content=content,
        media_type=content_types[format],
        headers={"Content-Disposition": f'attachment; filename="relatorio_{job.id}.{format}"'},
    )
