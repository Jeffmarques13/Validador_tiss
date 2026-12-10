from __future__ import annotations

import hashlib
import io
import re
import unicodedata
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import BinaryIO, Iterator, Optional

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import TussTableMetadata, TussTerm

MAX_ARCHIVE_ENTRIES = 10_000
MAX_WORKBOOK_BYTES = 100 * 1024 * 1024
HEADER_SCAN_ROWS = 30
TABLES = {
    "18": ("Diárias, taxas e gases medicinais", "DIARIAS_TAXAS_GASES"),
    "19": ("Materiais e OPME", "MATERIAIS_OPME"),
    "20": ("Medicamentos", "MEDICAMENTOS"),
    "22": ("Procedimentos e eventos em saúde", "PROCEDIMENTOS"),
}
TERM_INSERT_BATCH_SIZE = 2_000


class TussCatalogError(ValueError):
    pass


def _normalized(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).lower().split())


def _parse_workbook_date(value: object) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        for date_format in ("%d/%m/%Y", "%d/%m/%y"):
            try:
                return datetime.strptime(text, date_format).date()
            except ValueError:
                continue
    raise TussCatalogError(f"Data de vigência inválida na planilha oficial: {text!r}.")


def _find_workbooks(archive: zipfile.ZipFile, table_code: str) -> list[zipfile.ZipInfo]:
    if len(archive.infolist()) > MAX_ARCHIVE_ENTRIES:
        raise TussCatalogError("O pacote TUSS contém uma quantidade excessiva de arquivos.")
    candidates = []
    for info in archive.infolist():
        if info.is_dir():
            continue
        path = info.filename.replace("\\", "/")
        if path.startswith("/") or re.match(r"^[A-Za-z]:", path) or ".." in path.split("/"):
            raise TussCatalogError(f"Caminho inseguro encontrado no pacote TUSS: {path}")
        normalized_path = _normalized(path)
        if (
            path.lower().endswith(".xlsx")
            and re.search(rf"\btuss\s+{re.escape(table_code)}(?!\d)", normalized_path)
            and not Path(path).name.startswith("~$")
        ):
            candidates.append(info)
    if not candidates:
        raise TussCatalogError(f"A planilha oficial TUSS {table_code} não foi encontrada no pacote.")
    for workbook_info in candidates:
        if workbook_info.file_size > MAX_WORKBOOK_BYTES:
            raise TussCatalogError(
                f"A planilha TUSS {table_code} excede o limite de tamanho permitido."
            )
        if workbook_info.compress_size and workbook_info.file_size / workbook_info.compress_size > 250:
            raise TussCatalogError(
                f"A taxa de compressão da planilha TUSS {table_code} excede o limite permitido."
            )
    return sorted(candidates, key=lambda info: info.filename)


def _iter_workbook_terms(
    workbook_source: bytes | BinaryIO,
) -> Iterator[tuple[str, str, Optional[date], Optional[date], Optional[date]]]:
    try:
        source = io.BytesIO(workbook_source) if isinstance(workbook_source, bytes) else workbook_source
        workbook = load_workbook(source, read_only=True, data_only=True)
    except (InvalidFileException, OSError, ValueError) as exc:
        raise TussCatalogError(f"Não foi possível abrir a planilha TUSS: {exc}") from exc

    try:
        sheet = workbook.active
        headers: dict[str, int] = {}
        for row_number, row in enumerate(
            sheet.iter_rows(min_row=1, max_row=HEADER_SCAN_ROWS, values_only=True),
            start=1,
        ):
            normalized = [_normalized(value) for value in row]
            if "codigo do termo" in normalized and "termo" in normalized:
                headers = {name: index for index, name in enumerate(normalized) if name}
                header_row = row_number
                break
        if not headers:
            raise TussCatalogError("Cabeçalho de colunas TUSS não reconhecido na planilha oficial.")

        required = {
            "codigo do termo",
            "termo",
            "data de inicio de vigencia",
            "data de fim de vigencia",
            "data de fim de implantacao",
        }
        missing = required.difference(headers)
        if missing:
            raise TussCatalogError(
                f"Faltam colunas obrigatórias na planilha TUSS: {', '.join(sorted(missing))}."
            )

        code_index = headers["codigo do termo"]
        term_index = headers["termo"]
        start_index = headers["data de inicio de vigencia"]
        end_index = headers["data de fim de vigencia"]
        implementation_index = headers["data de fim de implantacao"]
        found_terms = 0
        for row in sheet.iter_rows(min_row=header_row + 1, values_only=True):
            if len(row) <= max(code_index, term_index, start_index, end_index, implementation_index):
                continue
            raw_code = row[code_index]
            description = str(row[term_index] or "").strip()
            if raw_code is None or not description:
                continue
            code_text = str(raw_code).strip()
            if code_text.endswith(".0") and code_text[:-2].isdigit():
                code_text = code_text[:-2]
            if not code_text.isdigit():
                raise TussCatalogError(f"Código TUSS inválido na planilha oficial: {code_text!r}.")
            found_terms += 1
            yield (
                code_text,
                description,
                _parse_workbook_date(row[start_index]),
                _parse_workbook_date(row[end_index]),
                _parse_workbook_date(row[implementation_index]),
            )
        if not found_terms:
            raise TussCatalogError("A planilha TUSS oficial não contém termos reconhecíveis.")
    finally:
        workbook.close()



def _iter_table_terms(
    archive: zipfile.ZipFile,
    table_code: str,
    workbook_infos: Optional[list[zipfile.ZipInfo]] = None,
) -> Iterator[tuple[str, str, Optional[date], Optional[date], Optional[date]]]:
    seen_codes: set[str] = set()
    for workbook_info in workbook_infos or _find_workbooks(archive, table_code):
        with archive.open(workbook_info) as workbook_source:
            for term in _iter_workbook_terms(workbook_source):
                if term[0] in seen_codes:
                    raise TussCatalogError(
                        f"Código TUSS duplicado na tabela {table_code}: {term[0]}."
                    )
                seen_codes.add(term[0])
                yield term


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def load_latest_local_tuss22_catalog(db: Session) -> tuple[TussTableMetadata, bool]:
    """Load only table 22 from the newest local ANS TUSS ZIP."""
    metadata_rows, imported_tables = _load_latest_local_tuss_catalog(db, ("22",))
    return metadata_rows[0], "22" in imported_tables


def load_latest_local_tuss_catalog(
    db: Session,
) -> tuple[list[TussTableMetadata], list[str]]:
    """Import ANS TUSS tables 19, 20, and 22 from the newest official local ZIP."""
    return _load_latest_local_tuss_catalog(db, tuple(TABLES))


def _load_latest_local_tuss_catalog(
    db: Session,
    table_codes: tuple[str, ...],
) -> tuple[list[TussTableMetadata], list[str]]:
    downloads_dir = get_settings().tuss_catalog_dir.parent / "official_downloads"
    packages = sorted(downloads_dir.glob("tuss_conceitos_*.zip"))
    if not packages:
        raise FileNotFoundError("Nenhum pacote tuss_conceitos_*.zip foi encontrado no catálogo local.")
    archive_path = packages[-1]
    match = re.fullmatch(r"tuss_conceitos_(\d{4})(\d{2})\.zip", archive_path.name)
    if not match:
        raise TussCatalogError(f"Nome de pacote TUSS não reconhecido: {archive_path.name}.")
    competence = f"{match.group(1)}-{match.group(2)}"
    package_hash = _sha256_file(archive_path)

    try:
        with zipfile.ZipFile(archive_path) as archive:
            table_workbooks = {
                table_code: _find_workbooks(archive, table_code)
                for table_code in table_codes
            }
    except zipfile.BadZipFile as exc:
        raise TussCatalogError(f"Pacote TUSS inválido: {exc}") from exc

    source_url = "https://www.gov.br/ans/pt-br/assuntos/prestadores/tuss-tabelas-unificadas-da-saude-suplementar"
    metadata_rows: list[TussTableMetadata] = []
    imported_tables: list[str] = []
    for table_code in table_codes:
        table_name, category = TABLES[table_code]
        existing = (
            db.query(TussTableMetadata)
            .filter(
                TussTableMetadata.table_code == table_code,
                TussTableMetadata.sha256_hash == package_hash,
            )
            .first()
        )
        db.query(TussTableMetadata).filter(
            TussTableMetadata.table_code == table_code,
            TussTableMetadata.is_active.is_(True),
        ).update({TussTableMetadata.is_active: False}, synchronize_session="fetch")

        if existing is not None:
            existing.is_active = True
            metadata_rows.append(existing)
            continue

        metadata = TussTableMetadata(
            table_code=table_code,
            table_name=table_name,
            category=category,
            version_competence=competence,
            official_source_url=source_url,
            sha256_hash=package_hash,
            records_count=0,
            is_active=True,
        )
        db.add(metadata)
        db.flush()
        metadata_rows.append(metadata)
        imported_tables.append(table_code)
        batch: list[dict[str, object]] = []
        records_count = 0
        with zipfile.ZipFile(archive_path) as archive:
            for code, description, start_date, end_date, end_implementation in _iter_table_terms(
                archive,
                table_code,
                table_workbooks[table_code],
            ):
                batch.append(
                    {
                        "table_code": table_code,
                        "term_code": code,
                        "description": description,
                        "category": category,
                        "start_validity": start_date,
                        "end_validity": end_date,
                        "end_implementation": end_implementation,
                        "competence_version": competence,
                        "official_source": source_url,
                    }
                )
                records_count += 1
                if len(batch) == TERM_INSERT_BATCH_SIZE:
                    db.bulk_insert_mappings(TussTerm, batch)
                    batch.clear()
            if batch:
                db.bulk_insert_mappings(TussTerm, batch)
        metadata.records_count = records_count
    db.flush()
    return metadata_rows, imported_tables
