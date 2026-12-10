from __future__ import annotations

import csv
import io
import os
import string
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models import CustomOperatorCode, OperatorSpreadsheetSource, User
from app.db.session import get_db
from app.modules.audit_lgpd.service import record_audit_event
from app.modules.auth.dependencies import get_client_ip, get_current_user, require_roles
from app.modules.catalog.spreadsheet_engine import (
    SUPPORTED_EXTENSIONS,
    clean_code_value,
    detect_layout_from_rows,
    inspect_spreadsheet_path,
    iter_pdf_rows,
    parse_optional_date,
    resolve_files_for_path,
)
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
    if not filename.endswith((".csv", ".txt", ".xlsx", ".xls", ".pdf")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Envie um arquivo .xlsx, .xls, .csv, .txt ou .pdf para importação em lote.",
        )

    raw = await file.read(MAX_IMPORT_BYTES + 1)
    if not raw or len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Arquivo vazio ou excede o limite de 10 MB.",
        )

    rows_data: list[list[object]] = []
    datemode = 0
    if filename.endswith((".csv", ".txt")):
        text = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "iso-8859-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise HTTPException(status_code=400, detail="Não foi possível decodificar o CSV.")
        lines = text.splitlines()
        sample_line = next((ln for ln in lines[:10] if ln.strip()), lines[0] if lines else "")
        delimiter = max([";", ",", "\t", "|"], key=lambda d: sample_line.count(d))
        if sample_line.count(delimiter) == 0:
            delimiter = ";"
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        rows_data = [list(r) for r in reader if any(cell.strip() for cell in r)]
    elif filename.endswith(".xls"):
        try:
            import xlrd

            wb = xlrd.open_workbook(file_contents=raw)
            datemode = wb.datemode
            sheet = wb.sheet_by_index(0)
            for r_idx in range(sheet.nrows):
                r_vals = sheet.row_values(r_idx)
                if any(cell is not None and str(cell).strip() != "" for cell in r_vals):
                    rows_data.append(list(r_vals))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Planilha Excel (.xls) inválida: {exc}") from exc
    elif filename.endswith(".pdf"):
        try:
            rows_data = list(iter_pdf_rows(raw))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Arquivo PDF inválido ou ilegível: {exc}") from exc
    else:
        try:
            wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            sheet = wb.active
            for r in sheet.iter_rows(values_only=True):
                if any(cell is not None and str(cell).strip() != "" for cell in r):
                    rows_data.append(list(r))
            wb.close()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Planilha Excel (.xlsx) inválida: {exc}") from exc

    if len(rows_data) < 2:
        raise HTTPException(
            status_code=400,
            detail="O arquivo precisa conter cabeçalho e pelo menos uma linha de código.",
        )

    layout = detect_layout_from_rows(rows_data[:60])
    headers = [_norm_header(c) for c in layout.columns]

    def _find_col(*aliases: str) -> Optional[int]:
        for idx, h in enumerate(headers):
            if h in aliases:
                return idx
        return None

    col_code = layout.code_col_idx
    col_table = layout.table_col_idx
    col_desc = layout.desc_col_idx
    col_ans = _find_col("operadora", "registro_ans", "registro ans", "ans", "operator_ans_code")
    col_start = layout.start_date_col_idx
    col_end = layout.end_date_col_idx
    col_notes = _find_col("observacao", "observacoes", "notes", "obs")

    if col_code is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Não foi possível detectar automaticamente a coluna de código nesta planilha. "
                "Use a opção 'Direcionar Pasta / Arquivo Excel' abaixo para pré-visualizar e escolher a coluna."
            ),
        )

    imported = 0
    updated = 0
    skipped = 0
    errors: list[str] = []

    for line_idx, r in enumerate(rows_data[layout.header_row_index :], start=layout.header_row_index + 1):
        def _cell(idx: Optional[int]) -> Optional[object]:
            if idx is None or idx >= len(r):
                return None
            return r[idx]

        raw_code = _cell(col_code)
        code_str = clean_code_value(raw_code)
        if not code_str:
            skipped += 1
            continue

        table_val = clean_code_value(_cell(col_table)) or (default_table_code or "00")
        desc_val = str(_cell(col_desc) or f"Código próprio {code_str}").strip()
        ans_raw = _cell(col_ans)
        ans_val = clean_code_value(ans_raw) or default_operator_ans_code
        notes_val = str(_cell(col_notes)).strip() if _cell(col_notes) is not None else None

        try:
            start_d = parse_optional_date(_cell(col_start), datemode)
            end_d = parse_optional_date(_cell(col_end), datemode)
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


# ==============================================================================
# Direct Local / Network Folder & Excel/CSV Spreadsheet Sources (On-Demand Read)
# ==============================================================================


class SpreadsheetInspectRequest(BaseModel):
    path: str = Field(..., min_length=2, max_length=1024)
    sample_file_name: Optional[str] = None
    sheet_name: Optional[str] = None
    header_row_index: Optional[int] = Field(None, ge=1, le=200)
    code_column: Optional[str] = None
    description_column: Optional[str] = None
    table_column: Optional[str] = None
    start_date_column: Optional[str] = None
    end_date_column: Optional[str] = None


class SpreadsheetSourceCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    operator_ans_code: Optional[str] = Field(None, max_length=16)
    default_table_code: str = Field("*", max_length=16)
    path: str = Field(..., min_length=2, max_length=1024)
    sheet_name: Optional[str] = None
    header_row_index: Optional[int] = Field(None, ge=1, le=200)
    code_column: Optional[str] = None
    description_column: Optional[str] = None
    table_column: Optional[str] = None
    start_date_column: Optional[str] = None
    end_date_column: Optional[str] = None


class SpreadsheetSourceRead(BaseModel):
    id: str
    name: str
    operator_ans_code: Optional[str] = None
    default_table_code: str
    path: str
    source_kind: str
    sheet_name: Optional[str] = None
    header_row_index: Optional[int] = None
    code_column: Optional[str] = None
    description_column: Optional[str] = None
    table_column: Optional[str] = None
    start_date_column: Optional[str] = None
    end_date_column: Optional[str] = None
    is_active: bool
    created_at: datetime
    path_available: bool = False
    files_count: int = 0


@router.get("/sources/browse")
def browse_filesystem_for_spreadsheets(
    path: Optional[str] = Query(None, description="Diretório a listar; se vazio, abre Documentos/Home e lista unidades"),
    _user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
) -> dict:
    """List accessible subdirectories and supported spreadsheet files (.xlsx, .xls, .csv, .txt) for visual folder picking."""
    # Quick shortcuts & drives
    shortcuts: list[dict[str, str]] = []
    home = Path.home()
    for label, candidate in (
        ("Documentos", home / "Documents"),
        ("Área de Trabalho", home / "Desktop"),
        ("Downloads", home / "Downloads"),
        ("Pasta do Usuário", home),
    ):
        if candidate.exists() and candidate.is_dir():
            shortcuts.append({"label": label, "path": str(candidate)})

    drives: list[dict[str, str]] = []
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            drv = Path(f"{letter}:\\")
            try:
                if drv.exists():
                    drives.append({"label": f"Disco {letter}:\\", "path": str(drv)})
            except OSError:
                continue
    else:
        drives.append({"label": "Raiz (/)", "path": "/"})

    if path and path.strip():
        target = Path(path.strip().strip('"').strip("'"))
        if target.is_file():
            target = target.parent
    else:
        docs = home / "Documents"
        target = docs if docs.exists() else home

    if not target.exists() or not target.is_dir():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Diretório não encontrado ou inacessível: '{target}'.",
        )

    directories: list[dict[str, str]] = []
    files: list[dict[str, object]] = []
    try:
        entries = list(target.iterdir())
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Sem permissão de leitura na pasta '{target}'.",
        ) from exc

    for entry in entries:
        try:
            name = entry.name
            if name.startswith("~$") or name.startswith("."):
                continue
            if entry.is_dir():
                directories.append({"name": name, "path": str(entry)})
            elif entry.is_file() and entry.suffix.lower() in SUPPORTED_EXTENSIONS:
                stat = entry.stat()
                files.append(
                    {
                        "name": name,
                        "path": str(entry),
                        "size_bytes": stat.st_size,
                        "extension": entry.suffix.lower(),
                    }
                )
        except OSError:
            continue

    directories.sort(key=lambda d: d["name"].lower())
    files.sort(key=lambda f: str(f["name"]).lower())

    parent_path: Optional[str] = None
    if target.parent != target:
        parent_path = str(target.parent)

    return {
        "current_path": str(target),
        "parent_path": parent_path,
        "shortcuts": shortcuts,
        "drives": drives,
        "directories": directories,
        "files": files,
    }


@router.post("/sources/inspect")
def inspect_direct_spreadsheet_source(
    payload: SpreadsheetInspectRequest,
    _user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
) -> dict:
    """Inspect a local/network folder or Excel/CSV file, auto-detect layout, and return preview rows."""
    try:
        return inspect_spreadsheet_path(
            payload.path,
            sample_file_name=payload.sample_file_name,
            sheet_name=payload.sheet_name,
            header_row_index=payload.header_row_index,
            code_column=payload.code_column,
            description_column=payload.description_column,
            table_column=payload.table_column,
            start_date_column=payload.start_date_column,
            end_date_column=payload.end_date_column,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Não foi possível ler a planilha/pasta informada: {exc}",
        ) from exc


@router.get("/sources", response_model=List[SpreadsheetSourceRead])
def list_direct_spreadsheet_sources(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[SpreadsheetSourceRead]:
    rows = (
        db.query(OperatorSpreadsheetSource)
        .filter(OperatorSpreadsheetSource.is_active.is_(True))
        .order_by(OperatorSpreadsheetSource.created_at.desc())
        .all()
    )
    out: List[SpreadsheetSourceRead] = []
    for r in rows:
        available = False
        files_count = 0
        try:
            _, files = resolve_files_for_path(r.path)
            available = True
            files_count = len(files)
        except Exception:
            available = False
        out.append(
            SpreadsheetSourceRead(
                id=r.id,
                name=r.name,
                operator_ans_code=r.operator_ans_code,
                default_table_code=r.default_table_code,
                path=r.path,
                source_kind=r.source_kind,
                sheet_name=r.sheet_name,
                header_row_index=r.header_row_index,
                code_column=r.code_column,
                description_column=r.description_column,
                table_column=r.table_column,
                start_date_column=r.start_date_column,
                end_date_column=r.end_date_column,
                is_active=r.is_active,
                created_at=r.created_at,
                path_available=available,
                files_count=files_count,
            )
        )
    return out


@router.post("/sources", response_model=SpreadsheetSourceRead, status_code=status.HTTP_201_CREATED)
def create_direct_spreadsheet_source(
    payload: SpreadsheetSourceCreateRequest,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> SpreadsheetSourceRead:
    clean_path = payload.path.strip().strip('"').strip("'")
    try:
        kind, files = resolve_files_for_path(clean_path)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    clean_ans = _clean_ans_code(payload.operator_ans_code)
    default_tab = payload.default_table_code.strip() or "*"
    if default_tab != "*":
        norm = normalize_table_code(default_tab)
        if norm is None:
            raise HTTPException(status_code=400, detail=f"Tabela padrão inválida: '{default_tab}'.")
        default_tab = format_display_table_code(norm)

    row = OperatorSpreadsheetSource(
        name=payload.name.strip(),
        operator_ans_code=clean_ans,
        default_table_code=default_tab,
        path=clean_path,
        source_kind=kind,
        sheet_name=(payload.sheet_name or "").strip() or None,
        header_row_index=payload.header_row_index,
        code_column=(payload.code_column or "").strip() or None,
        description_column=(payload.description_column or "").strip() or None,
        table_column=(payload.table_column or "").strip() or None,
        start_date_column=(payload.start_date_column or "").strip() or None,
        end_date_column=(payload.end_date_column or "").strip() or None,
        is_active=True,
        created_by_id=current_user.id,
    )
    db.add(row)
    db.flush()

    record_audit_event(
        db,
        action="SPREADSHEET_SOURCE_CREATED",
        resource_type="OPERATOR_SPREADSHEET_SOURCE",
        resource_id=row.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "name": row.name,
            "operator_ans_code": row.operator_ans_code,
            "path": row.path,
            "source_kind": kind,
            "files_count": len(files),
        },
        commit=False,
    )
    db.commit()
    db.refresh(row)

    return SpreadsheetSourceRead(
        id=row.id,
        name=row.name,
        operator_ans_code=row.operator_ans_code,
        default_table_code=row.default_table_code,
        path=row.path,
        source_kind=row.source_kind,
        sheet_name=row.sheet_name,
        header_row_index=row.header_row_index,
        code_column=row.code_column,
        description_column=row.description_column,
        table_column=row.table_column,
        start_date_column=row.start_date_column,
        end_date_column=row.end_date_column,
        is_active=row.is_active,
        created_at=row.created_at,
        path_available=True,
        files_count=len(files),
    )


@router.delete("/sources/{source_id}")
def delete_direct_spreadsheet_source(
    source_id: str,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "AUDITOR", "FATURISTA")),
    db: Session = Depends(get_db),
) -> dict:
    row = (
        db.query(OperatorSpreadsheetSource)
        .filter(OperatorSpreadsheetSource.id == source_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Fonte de planilha não encontrada.")
    row.is_active = False
    record_audit_event(
        db,
        action="SPREADSHEET_SOURCE_DELETED",
        resource_type="OPERATOR_SPREADSHEET_SOURCE",
        resource_id=row.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={"name": row.name, "path": row.path},
        commit=False,
    )
    db.commit()
    return {"message": "Direcionamento de pasta/planilha removido com sucesso."}
