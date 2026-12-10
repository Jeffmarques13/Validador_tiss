from __future__ import annotations

import csv
import io
import unicodedata
from datetime import date, datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models import CustomOperatorCode, User
from app.db.session import get_db
from app.modules.audit_lgpd.service import record_audit_event
from app.modules.auth.dependencies import get_client_ip, get_current_user, require_roles
from app.modules.validator_engine.tuss_validator import format_display_table_code, normalize_table_code

router = APIRouter(prefix="/api/catalog/custom-codes", tags=["Códigos Próprios e Exceções por Operadora"])

MAX_IMPORT_BYTES = 10 * 1024 * 1024


class CustomCodeCreateRequest(BaseModel):
    operator_ans_code: Optional[str] = Field(
        None,
        max_length=16,
        description="Registro ANS da operadora (opcional; vazio = vale para todas as operadoras)",
    )
    table_code: str = Field(..., min_length=1, max_length=16, description="Ex: 00, 18, 19, 20, 22, 98")
    code: str = Field(..., min_length=1, max_length=32)
    description: str = Field(..., min_length=2, max_length=500)
    start_validity: Optional[date] = None
    end_validity: Optional[date] = None
    notes: Optional[str] = Field(None, max_length=500)


class CustomCodeRead(BaseModel):
    id: str
    operator_ans_code: Optional[str] = None
    table_code: str
    code: str
    description: str
    start_validity: Optional[date] = None
    end_validity: Optional[date] = None
    notes: Optional[str] = None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class CustomCodeImportResponse(BaseModel):
    imported: int
    updated: int
    skipped: int
    errors: List[str] = []


def _norm_header(val: object) -> str:
    txt = unicodedata.normalize("NFKD", str(val or ""))
    return " ".join("".join(c for c in txt if not unicodedata.combining(c)).lower().split())


def _parse_optional_date(val: object) -> Optional[date]:
    if val is None or str(val).strip() == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    txt = str(val).strip()
    try:
        return date.fromisoformat(txt)
    except ValueError:
        for fmt in ("%d/%m/%Y", "%d/%m/%y"):
            try:
                return datetime.strptime(txt, fmt).date()
            except ValueError:
                continue
    raise ValueError(f"Data inválida: '{txt}'")


def _clean_ans_code(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    cleaned = "".join(ch for ch in val.strip() if ch.isdigit())
    return cleaned or None


def _upsert_custom_code(
    db: Session,
    *,
    operator_ans_code: Optional[str],
    table_code: str,
    code: str,
    description: str,
    start_validity: Optional[date],
    end_validity: Optional[date],
    notes: Optional[str],
    user_id: str,
) -> tuple[CustomOperatorCode, bool]:
    norm_table = normalize_table_code(table_code)
    if norm_table is None:
        raise ValueError(f"Código de tabela inválido: '{table_code}'.")
    display_table = format_display_table_code(norm_table)
    clean_code = code.strip()
    if not clean_code:
        raise ValueError("Código do procedimento/item não pode ser vazio.")
    clean_ans = _clean_ans_code(operator_ans_code)

    existing = (
        db.query(CustomOperatorCode)
        .filter(
            CustomOperatorCode.operator_ans_code == clean_ans,
            CustomOperatorCode.table_code == display_table,
            CustomOperatorCode.code == clean_code,
        )
        .first()
    )
    if existing is not None:
        existing.description = description.strip()
        existing.start_validity = start_validity
        existing.end_validity = end_validity
        existing.notes = notes.strip() if notes else existing.notes
        existing.is_active = True
        return existing, False

    row = CustomOperatorCode(
        operator_ans_code=clean_ans,
        table_code=display_table,
        code=clean_code,
        description=description.strip(),
        start_validity=start_validity,
        end_validity=end_validity,
        notes=notes.strip() if notes else None,
        is_active=True,
        created_by_id=user_id,
    )
    db.add(row)
    return row, True


@router.get("", response_model=List[CustomCodeRead])
def list_custom_codes(
    operator_ans_code: Optional[str] = Query(None),
    table_code: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[CustomCodeRead]:
    query = db.query(CustomOperatorCode).filter(CustomOperatorCode.is_active.is_(True))
    if operator_ans_code:
        query = query.filter(CustomOperatorCode.operator_ans_code == _clean_ans_code(operator_ans_code))
    if table_code:
        norm = normalize_table_code(table_code)
        if norm is not None:
            query = query.filter(CustomOperatorCode.table_code == format_display_table_code(norm))
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                CustomOperatorCode.code.ilike(pattern),
                CustomOperatorCode.description.ilike(pattern),
                CustomOperatorCode.operator_ans_code.ilike(pattern),
            )
        )
    rows = query.order_by(CustomOperatorCode.created_at.desc()).limit(limit).all()
    return [CustomCodeRead.model_validate(r) for r in rows]


@router.post("", response_model=CustomCodeRead, status_code=status.HTTP_201_CREATED)
def create_custom_code(
    payload: CustomCodeCreateRequest,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> CustomCodeRead:
    try:
        row, created = _upsert_custom_code(
            db,
            operator_ans_code=payload.operator_ans_code,
            table_code=payload.table_code,
            code=payload.code,
            description=payload.description,
            start_validity=payload.start_validity,
            end_validity=payload.end_validity,
            notes=payload.notes,
            user_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    db.flush()
    record_audit_event(
        db,
        action="CUSTOM_CODE_CREATED" if created else "CUSTOM_CODE_UPDATED",
        resource_type="CUSTOM_OPERATOR_CODE",
        resource_id=row.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "operator_ans_code": row.operator_ans_code,
            "table_code": row.table_code,
            "code": row.code,
        },
        commit=False,
    )
    db.commit()
    db.refresh(row)
    return CustomCodeRead.model_validate(row)


@router.post("/import", response_model=CustomCodeImportResponse)
async def import_custom_codes_file(
    request: Request,
    file: UploadFile = File(...),
    default_operator_ans_code: Optional[str] = Query(None),
    default_table_code: Optional[str] = Query(None),
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> CustomCodeImportResponse:
    """
    Bulk import proprietary/contractual codes from CSV (comma or semicolon) or Excel (.xlsx).
    Accepted column names (case/accent insensitive):
      - tabela / codigo_tabela / table_code
      - codigo / codigo_procedimento / codigo_termo / code
      - descricao / termo / description
      - operadora / registro_ans / operator_ans_code (optional)
      - inicio_vigencia / data_inicio / start_validity (optional)
      - fim_vigencia / data_fim / end_validity (optional)
      - observacao / notes (optional)
    """
    filename = (file.filename or "").lower()
    if not filename.endswith((".csv", ".xlsx")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Envie um arquivo .csv ou .xlsx para importação em lote.",
        )

    raw = await file.read(MAX_IMPORT_BYTES + 1)
    if not raw or len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Arquivo vazio ou excede o limite de 10 MB.",
        )

    rows_data: list[list[object]] = []
    if filename.endswith(".csv"):
        text = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "iso-8859-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise HTTPException(status_code=400, detail="Não foi possível decodificar o CSV.")
        delimiter = ";" if text.splitlines()[0].count(";") >= text.splitlines()[0].count(",") else ","
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        rows_data = [list(r) for r in reader if any(cell.strip() for cell in r)]
    else:
        try:
            wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            sheet = wb.active
            for r in sheet.iter_rows(values_only=True):
                if any(cell is not None and str(cell).strip() != "" for cell in r):
                    rows_data.append(list(r))
            wb.close()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Planilha Excel inválida: {exc}") from exc

    if len(rows_data) < 2:
        raise HTTPException(
            status_code=400,
            detail="O arquivo precisa conter cabeçalho e pelo menos uma linha de código.",
        )

    headers = [_norm_header(c) for c in rows_data[0]]

    def _find_col(*aliases: str) -> Optional[int]:
        for idx, h in enumerate(headers):
            if h in aliases:
                return idx
        return None

    col_code = _find_col("codigo", "codigo_procedimento", "codigo do termo", "codigo_termo", "code", "cod")
    col_table = _find_col("tabela", "codigo_tabela", "codigo da tabela", "table_code", "tab")
    col_desc = _find_col("descricao", "termo", "description", "nome")
    col_ans = _find_col("operadora", "registro_ans", "registro ans", "ans", "operator_ans_code")
    col_start = _find_col("inicio_vigencia", "data_inicio", "data de inicio de vigencia", "start_validity")
    col_end = _find_col("fim_vigencia", "data_fim", "data de fim de vigencia", "end_validity")
    col_notes = _find_col("observacao", "observacoes", "notes", "obs")

    if col_code is None:
        raise HTTPException(
            status_code=400,
            detail="Coluna de código não encontrada. Use cabeçalho 'codigo' (e opcionalmente 'tabela', 'descricao', 'registro_ans').",
        )

    imported = 0
    updated = 0
    skipped = 0
    errors: list[str] = []

    for line_idx, r in enumerate(rows_data[1:], start=2):
        def _cell(idx: Optional[int]) -> Optional[object]:
            if idx is None or idx >= len(r):
                return None
            return r[idx]

        raw_code = _cell(col_code)
        if raw_code is None or str(raw_code).strip() == "":
            skipped += 1
            continue
        code_str = str(raw_code).strip()
        if code_str.endswith(".0") and code_str[:-2].isdigit():
            code_str = code_str[:-2]

        table_val = str(_cell(col_table) or default_table_code or "00").strip()
        if table_val.endswith(".0") and table_val[:-2].isdigit():
            table_val = table_val[:-2]

        desc_val = str(_cell(col_desc) or f"Código próprio {code_str}").strip()
        ans_raw = _cell(col_ans)
        ans_val = str(ans_raw).strip() if ans_raw is not None and str(ans_raw).strip() else default_operator_ans_code
        if ans_val and ans_val.endswith(".0") and ans_val[:-2].isdigit():
            ans_val = ans_val[:-2]
        notes_val = str(_cell(col_notes)).strip() if _cell(col_notes) is not None else None

        try:
            start_d = _parse_optional_date(_cell(col_start))
            end_d = _parse_optional_date(_cell(col_end))
            _, created = _upsert_custom_code(
                db,
                operator_ans_code=ans_val,
                table_code=table_val,
                code=code_str,
                description=desc_val,
                start_validity=start_d,
                end_validity=end_d,
                notes=notes_val,
                user_id=current_user.id,
            )
            if created:
                imported += 1
            else:
                updated += 1
        except ValueError as exc:
            skipped += 1
            if len(errors) < 20:
                errors.append(f"Linha {line_idx}: {exc}")

    record_audit_event(
        db,
        action="CUSTOM_CODES_BULK_IMPORTED",
        resource_type="CUSTOM_OPERATOR_CODE",
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "filename": file.filename,
            "imported": imported,
            "updated": updated,
            "skipped": skipped,
        },
        commit=False,
    )
    db.commit()

    return CustomCodeImportResponse(
        imported=imported,
        updated=updated,
        skipped=skipped,
        errors=errors,
    )


@router.delete("/{code_id}")
def delete_custom_code(
    code_id: str,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> dict:
    row = db.query(CustomOperatorCode).filter(CustomOperatorCode.id == code_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Código próprio não encontrado.")
    row.is_active = False
    record_audit_event(
        db,
        action="CUSTOM_CODE_DELETED",
        resource_type="CUSTOM_OPERATOR_CODE",
        resource_id=row.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={"table_code": row.table_code, "code": row.code},
        commit=False,
    )
    db.commit()
    return {"message": "Código próprio removido com sucesso."}
