from __future__ import annotations

import csv
import io
import os
import re
import threading
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pdfplumber
import xlrd
from openpyxl import load_workbook

SUPPORTED_EXTENSIONS = (".xlsx", ".xls", ".csv", ".txt", ".pdf")
PDF_TEXT_LINE_RE = re.compile(r"^\s*([0-9]{4,12}|[A-Za-z0-9][A-Za-z0-9.\-/]{3,14})\s+(?:[-–|]\s+)?(.+?)\s*$")
HEADER_SCAN_LIMIT = 35
PREVIEW_SAMPLE_ROWS = 8

CODE_HEADER_KEYWORDS = (
    "codigo do termo", "codigo_termo", "codigo_procedimento", "codigo procedimento",
    "codigo_tuss", "codigo tuss", "cod_tuss", "cod tuss", "cod_procedimento", "cod proced",
    "cd_procedimento", "cd_pro_fat", "cd_tuss", "codigo_item", "cod_item", "cod item",
    "codigo", "cod.", "cod", "code", "tuss", "amb", "cbhpm", "simpro", "brasindice", "item",
)
DESC_HEADER_KEYWORDS = (
    "descricao do procedimento", "descricao_procedimento", "descricao do termo", "descricao",
    "desc.", "desc", "termo", "nomenclatura", "nome do procedimento", "nome", "produto",
    "medicamento", "material", "especificacao", "apresentacao", "procedimento", "description",
)
TABLE_HEADER_KEYWORDS = (
    "codigo da tabela", "codigo_tabela", "cod_tabela", "cod tabela", "tabela", "tipo_tabela", "tab",
)
START_DATE_KEYWORDS = (
    "data de inicio de vigencia", "inicio de vigencia", "inicio_vigencia", "vigencia inicial",
    "data inicio", "data_inicio", "dt_inicio", "dt_ini", "start_validity",
)
END_DATE_KEYWORDS = (
    "data de fim de vigencia", "fim de vigencia", "fim_vigencia", "vigencia final",
    "data fim", "data_fim", "dt_fim", "end_validity",
)

CODE_VALUE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-/]{2,20}$")


@dataclass
class SpreadsheetTermEntry:
    code: str
    table_code: Optional[str]
    description: str
    start_validity: Optional[date]
    end_validity: Optional[date]
    source_file: str


@dataclass
class DetectedLayout:
    header_row_index: int  # 1-based
    columns: List[str]
    code_col_idx: Optional[int]
    desc_col_idx: Optional[int]
    table_col_idx: Optional[int]
    start_date_col_idx: Optional[int]
    end_date_col_idx: Optional[int]
    sample_rows: List[List[str]]


# Thread-safe in-memory index cache keyed by (file_path, mtime_ns, size, config_signature).
# Automatically reloads whenever a spreadsheet in the folder is modified or replaced!
_CACHE_LOCK = threading.RLock()
_FILE_INDEX_CACHE: Dict[Tuple[str, int, int, str], Dict[str, List[SpreadsheetTermEntry]]] = {}
MAX_CACHED_FILES = 32


def normalize_text(val: object) -> str:
    txt = unicodedata.normalize("NFKD", str(val or ""))
    cleaned = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return " ".join(cleaned.lower().strip().split())


def clean_code_value(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return str(val).strip()
    s = str(val).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        return s[:-2]
    return s


def parse_optional_date(val: object, datemode: int = 0) -> Optional[date]:
    if val is None or str(val).strip() == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, (int, float)) and val > 20000:
        try:
            dt_tuple = xlrd.xldate_as_tuple(float(val), datemode)
            return date(dt_tuple[0], dt_tuple[1], dt_tuple[2])
        except Exception:
            return None
    txt = str(val).strip()
    try:
        return date.fromisoformat(txt[:10])
    except ValueError:
        for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y/%m/%d"):
            try:
                return datetime.strptime(txt[:10], fmt).date()
            except ValueError:
                continue
    return None


def _match_header_index(norm_headers: List[str], keywords: Tuple[str, ...], exclude: set[int]) -> Optional[int]:
    # Pass 1: exact match
    for kw in keywords:
        for idx, h in enumerate(norm_headers):
            if idx in exclude or not h:
                continue
            if h == kw:
                return idx
    # Pass 2: substring match
    for kw in keywords:
        if len(kw) < 3:
            continue
        for idx, h in enumerate(norm_headers):
            if idx in exclude or not h:
                continue
            if kw in h:
                return idx
    return None


def _score_header_row(row: List[object]) -> int:
    norm = [normalize_text(c) for c in row]
    non_empty = [c for c in norm if c]
    if len(non_empty) < 1:
        return 0
    score = 0
    for cell in non_empty:
        if any(kw == cell or (len(kw) >= 4 and kw in cell) for kw in CODE_HEADER_KEYWORDS):
            score += 5
        if any(kw == cell or (len(kw) >= 4 and kw in cell) for kw in DESC_HEADER_KEYWORDS):
            score += 4
        if any(kw == cell for kw in TABLE_HEADER_KEYWORDS):
            score += 3
        if any(kw in cell for kw in ("vigencia", "valor", "porte", "ch", "uco", "preco", "unitario")):
            score += 2
    # Penalize title rows with only 1 very long cell
    if len(non_empty) == 1 and len(non_empty[0]) > 40:
        score -= 5
    return score


def _guess_columns_by_content(data_rows: List[List[object]], col_count: int) -> Tuple[Optional[int], Optional[int]]:
    """Heuristic fallback when column names are non-standard: detect code & description by cell patterns."""
    if not data_rows or col_count == 0:
        return None, None

    code_scores = [0] * col_count
    avg_lens = [0.0] * col_count

    for col in range(col_count):
        non_empty = 0
        code_like = 0
        total_len = 0
        for r in data_rows[:25]:
            if col >= len(r):
                continue
            val = clean_code_value(r[col])
            if not val:
                continue
            non_empty += 1
            total_len += len(val)
            if CODE_VALUE_RE.match(val) and any(ch.isdigit() for ch in val):
                code_like += 1
        if non_empty > 0:
            ratio = code_like / non_empty
            avg_len = total_len / non_empty
            avg_lens[col] = avg_len
            if ratio >= 0.7 and 3 <= avg_len <= 16:
                code_scores[col] = int(ratio * 100) + (20 if 6 <= avg_len <= 10 else 0)

    best_code = max(range(col_count), key=lambda c: code_scores[c])
    code_idx = best_code if code_scores[best_code] >= 70 else None

    desc_candidates = [c for c in range(col_count) if c != code_idx and avg_lens[c] >= 8.0]
    desc_idx = max(desc_candidates, key=lambda c: avg_lens[c]) if desc_candidates else None
    return code_idx, desc_idx


def _resolve_col_override(override: Optional[str], columns: List[str]) -> Optional[int]:
    if override is None or str(override).strip() == "":
        return None
    s = str(override).strip()
    if s.isdigit():
        idx = int(s)
        if 0 <= idx < len(columns):
            return idx
    norm_target = normalize_text(s)
    for idx, col in enumerate(columns):
        if normalize_text(col) == norm_target:
            return idx
    return None


def detect_layout_from_rows(
    head_rows: List[List[object]],
    *,
    header_row_override: Optional[int] = None,
    code_col_override: Optional[str] = None,
    desc_col_override: Optional[str] = None,
    table_col_override: Optional[str] = None,
    start_date_col_override: Optional[str] = None,
    end_date_col_override: Optional[str] = None,
) -> DetectedLayout:
    if not head_rows:
        return DetectedLayout(1, [], None, None, None, None, None, [])

    if header_row_override is not None and 1 <= header_row_override <= len(head_rows):
        best_header_idx = header_row_override - 1
    else:
        best_header_idx = 0
        best_score = -1
        for idx, r in enumerate(head_rows[:HEADER_SCAN_LIMIT]):
            sc = _score_header_row(r)
            if sc > best_score:
                best_score = sc
                best_header_idx = idx
        if best_score <= 0:
            # First non-empty row with >= 2 cells
            for idx, r in enumerate(head_rows[:HEADER_SCAN_LIMIT]):
                if sum(1 for c in r if c is not None and str(c).strip() != "") >= 2:
                    best_header_idx = idx
                    break

    raw_header = head_rows[best_header_idx]
    max_cols = max((len(r) for r in head_rows[best_header_idx : best_header_idx + 20]), default=len(raw_header))
    columns: List[str] = []
    for i in range(max_cols):
        val = raw_header[i] if i < len(raw_header) else None
        name = str(val).strip() if val is not None and str(val).strip() else f"Coluna {i + 1}"
        columns.append(name)

    norm_headers = [normalize_text(c) for c in columns]
    data_sample = head_rows[best_header_idx + 1 : best_header_idx + 1 + 25]

    used: set[int] = set()
    code_idx = _resolve_col_override(code_col_override, columns)
    if code_idx is None:
        code_idx = _match_header_index(norm_headers, CODE_HEADER_KEYWORDS, used)
    if code_idx is not None:
        used.add(code_idx)

    table_idx = _resolve_col_override(table_col_override, columns)
    if table_idx is None:
        table_idx = _match_header_index(norm_headers, TABLE_HEADER_KEYWORDS, used)
    if table_idx is not None:
        used.add(table_idx)

    desc_idx = _resolve_col_override(desc_col_override, columns)
    if desc_idx is None:
        desc_idx = _match_header_index(norm_headers, DESC_HEADER_KEYWORDS, used)
    if desc_idx is not None:
        used.add(desc_idx)

    start_idx = _resolve_col_override(start_date_col_override, columns)
    if start_idx is None:
        start_idx = _match_header_index(norm_headers, START_DATE_KEYWORDS, used)
    if start_idx is not None:
        used.add(start_idx)

    end_idx = _resolve_col_override(end_date_col_override, columns)
    if end_idx is None:
        end_idx = _match_header_index(norm_headers, END_DATE_KEYWORDS, used)

    # Content heuristic fallback if code or description still not detected
    if code_idx is None or desc_idx is None:
        g_code, g_desc = _guess_columns_by_content(data_sample, max_cols)
        if code_idx is None:
            code_idx = g_code
        if desc_idx is None and g_desc != code_idx:
            desc_idx = g_desc

    preview_rows: List[List[str]] = []
    for r in data_sample[:PREVIEW_SAMPLE_ROWS]:
        preview_rows.append(
            [clean_code_value(r[i]) if i == code_idx else str(r[i] or "").strip() for i in range(max_cols)]
        )

    return DetectedLayout(
        header_row_index=best_header_idx + 1,
        columns=columns,
        code_col_idx=code_idx,
        desc_col_idx=desc_idx,
        table_col_idx=table_idx,
        start_date_col_idx=start_idx,
        end_date_col_idx=end_idx,
        sample_rows=preview_rows,
    )


def list_sheets_of_file(file_path: Path) -> List[str]:
    ext = file_path.suffix.lower()
    if ext == ".xlsx":
        wb = load_workbook(file_path, read_only=True, data_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()
    if ext == ".xls":
        wb = xlrd.open_workbook(str(file_path), on_demand=True)
        try:
            return list(wb.sheet_names())
        finally:
            wb.release_resources()
    if ext == ".pdf":
        return ["PDF"]
    return ["CSV"]


def iter_pdf_rows(
    source: Path | bytes,
    max_rows: Optional[int] = None,
) -> Iterator[List[object]]:
    """
    Extract structured rows from a PDF (both bordered tables via pdfplumber.extract_tables()
    and borderless text lines 'CODE DESCRIPTION' as fallback).
    """
    opener = pdfplumber.open(io.BytesIO(source)) if isinstance(source, bytes) else pdfplumber.open(source)
    yielded = 0
    emitted_text_header = False

    with opener as pdf:
        for page in pdf.pages:
            page_had_table = False
            try:
                tables = page.extract_tables() or []
            except Exception:
                tables = []

            for table in tables:
                for raw_row in table:
                    if not raw_row:
                        continue
                    cleaned = [
                        " ".join(str(cell or "").split())
                        for cell in raw_row
                    ]
                    if not any(cleaned):
                        continue
                    page_had_table = True
                    yield cleaned
                    yielded += 1
                    if max_rows and yielded >= max_rows:
                        return

            if not page_had_table:
                text = page.extract_text() or ""
                for raw_line in text.splitlines():
                    line = raw_line.strip()
                    if not line:
                        continue
                    # Split multi-space columns first if present
                    parts = [p.strip() for p in re.split(r"\s{2,}", line) if p.strip()]
                    if len(parts) >= 2 and any(ch.isdigit() for ch in parts[0]):
                        if not emitted_text_header:
                            emitted_text_header = True
                            yield ["codigo", "descricao"] + [f"coluna_{i}" for i in range(3, len(parts) + 1)]
                            yielded += 1
                            if max_rows and yielded >= max_rows:
                                return
                        yield parts
                        yielded += 1
                        if max_rows and yielded >= max_rows:
                            return
                        continue

                    m = PDF_TEXT_LINE_RE.match(line)
                    if m and any(ch.isdigit() for ch in m.group(1)):
                        if not emitted_text_header:
                            emitted_text_header = True
                            yield ["codigo", "descricao"]
                            yielded += 1
                            if max_rows and yielded >= max_rows:
                                return
                        yield [m.group(1).strip(), m.group(2).strip()]
                        yielded += 1
                        if max_rows and yielded >= max_rows:
                            return


def _iter_file_rows(
    file_path: Path,
    sheet_name: Optional[str] = None,
    max_rows: Optional[int] = None,
) -> Tuple[Iterator[List[object]], int]:
    """Return (row_iterator, excel_datemode) for .xlsx, .xls, or .csv/.txt."""
    ext = file_path.suffix.lower()

    if ext == ".xlsx":
        def _gen_xlsx():
            wb = load_workbook(file_path, read_only=True, data_only=True)
            try:
                ws = wb[sheet_name] if (sheet_name and sheet_name in wb.sheetnames) else wb.active
                for count, row in enumerate(ws.iter_rows(values_only=True), start=1):
                    yield list(row)
                    if max_rows and count >= max_rows:
                        break
            finally:
                wb.close()
        return _gen_xlsx(), 0

    if ext == ".xls":
        def _gen_xls():
            wb = xlrd.open_workbook(str(file_path), on_demand=True)
            try:
                ws = wb.sheet_by_name(sheet_name) if (sheet_name and sheet_name in wb.sheet_names()) else wb.sheet_by_index(0)
                limit = min(ws.nrows, max_rows) if max_rows else ws.nrows
                for r in range(limit):
                    yield ws.row_values(r)
            finally:
                wb.release_resources()
        wb_meta = xlrd.open_workbook(str(file_path), on_demand=True)
        datemode = wb_meta.datemode
        wb_meta.release_resources()
        return _gen_xls(), datemode

    if ext == ".pdf":
        return iter_pdf_rows(file_path, max_rows=max_rows), 0

    # CSV / TXT
    def _gen_csv():
        raw = file_path.read_bytes()
        text = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "iso-8859-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = raw.decode("utf-8", errors="replace")
        lines = text.splitlines()
        if not lines:
            return
        # Detect delimiter from first 5 non-empty lines
        sample_line = next((ln for ln in lines[:10] if ln.strip()), lines[0])
        candidates = [";", ",", "\t", "|"]
        delim = max(candidates, key=lambda d: sample_line.count(d))
        if sample_line.count(delim) == 0:
            delim = ";"
        reader = csv.reader(io.StringIO(text), delimiter=delim)
        for count, row in enumerate(reader, start=1):
            yield list(row)
            if max_rows and count >= max_rows:
                break

    return _gen_csv(), 0


def resolve_files_for_path(path_str: str) -> Tuple[str, List[Path]]:
    """Resolve a FILE or FOLDER path into ('FILE'|'FOLDER', [list of supported files])."""
    p = Path(path_str.strip().strip('"').strip("'"))
    if not p.exists():
        raise FileNotFoundError(f"Caminho não encontrado no servidor: '{p}'.")
    if p.is_file():
        if p.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Formato não suportado ('{p.suffix}'). Use arquivos .xlsx, .xls, .csv, .txt ou .pdf."
            )
        return "FILE", [p]
    if p.is_dir():
        files = sorted(
            f
            for f in p.iterdir()
            if f.is_file()
            and f.suffix.lower() in SUPPORTED_EXTENSIONS
            and not f.name.startswith("~$")
        )
        if not files:
            raise FileNotFoundError(
                f"Nenhuma planilha ou PDF (.xlsx, .xls, .csv, .txt, .pdf) encontrado na pasta '{p}'."
            )
        return "FOLDER", files
    raise ValueError(f"O caminho informado não é um arquivo nem uma pasta válida: '{p}'.")


def inspect_spreadsheet_path(
    path_str: str,
    *,
    sample_file_name: Optional[str] = None,
    sheet_name: Optional[str] = None,
    header_row_index: Optional[int] = None,
    code_column: Optional[str] = None,
    description_column: Optional[str] = None,
    table_column: Optional[str] = None,
    start_date_column: Optional[str] = None,
    end_date_column: Optional[str] = None,
) -> Dict[str, Any]:
    kind, files = resolve_files_for_path(path_str)
    target = files[0]
    if sample_file_name:
        for f in files:
            if f.name == sample_file_name:
                target = f
                break

    sheets = list_sheets_of_file(target)
    chosen_sheet = sheet_name if (sheet_name and sheet_name in sheets) else sheets[0]

    row_iter, _ = _iter_file_rows(target, sheet_name=chosen_sheet, max_rows=HEADER_SCAN_LIMIT + 30)
    head_rows = list(row_iter)
    layout = detect_layout_from_rows(
        head_rows,
        header_row_override=header_row_index,
        code_col_override=code_column,
        desc_col_override=description_column,
        table_col_override=table_column,
        start_date_col_override=start_date_column,
        end_date_col_override=end_date_column,
    )

    return {
        "source_kind": kind,
        "resolved_path": str(Path(path_str.strip().strip('"').strip("'"))),
        "files_found": [f.name for f in files],
        "inspected_file": target.name,
        "sheets": sheets,
        "selected_sheet": chosen_sheet,
        "detected_header_row": layout.header_row_index,
        "columns": layout.columns,
        "detected_code_column": layout.columns[layout.code_col_idx] if layout.code_col_idx is not None else None,
        "detected_description_column": layout.columns[layout.desc_col_idx] if layout.desc_col_idx is not None else None,
        "detected_table_column": layout.columns[layout.table_col_idx] if layout.table_col_idx is not None else None,
        "detected_start_date_column": layout.columns[layout.start_date_col_idx] if layout.start_date_col_idx is not None else None,
        "detected_end_date_column": layout.columns[layout.end_date_col_idx] if layout.end_date_col_idx is not None else None,
        "sample_rows": layout.sample_rows,
    }


def _build_file_index(
    file_path: Path,
    *,
    sheet_name: Optional[str],
    header_row_index: Optional[int],
    code_column: Optional[str],
    description_column: Optional[str],
    table_column: Optional[str],
    start_date_column: Optional[str],
    end_date_column: Optional[str],
) -> Dict[str, List[SpreadsheetTermEntry]]:
    """Read a spreadsheet directly from disk and return code -> entries dict."""
    sheets_to_read = [sheet_name] if sheet_name else list_sheets_of_file(file_path)
    index: Dict[str, List[SpreadsheetTermEntry]] = {}

    for sh in sheets_to_read:
        try:
            head_iter, _ = _iter_file_rows(file_path, sheet_name=sh, max_rows=HEADER_SCAN_LIMIT + 25)
            head_rows = list(head_iter)
        except Exception:
            continue

        layout = detect_layout_from_rows(
            head_rows,
            header_row_override=header_row_index,
            code_col_override=code_column,
            desc_col_override=description_column,
            table_col_override=table_column,
            start_date_col_override=start_date_column,
            end_date_col_override=end_date_column,
        )
        if layout.code_col_idx is None:
            continue

        code_i = layout.code_col_idx
        desc_i = layout.desc_col_idx
        tab_i = layout.table_col_idx
        start_i = layout.start_date_col_idx
        end_i = layout.end_date_col_idx

        full_iter, datemode = _iter_file_rows(file_path, sheet_name=sh, max_rows=None)
        for row_num, row in enumerate(full_iter, start=1):
            if row_num <= layout.header_row_index:
                continue
            if code_i >= len(row):
                continue
            code_val = clean_code_value(row[code_i])
            if not code_val:
                continue

            desc_val = (
                str(row[desc_i]).strip()
                if (desc_i is not None and desc_i < len(row) and row[desc_i] is not None)
                else f"Código {code_val}"
            )
            tab_val = (
                clean_code_value(row[tab_i])
                if (tab_i is not None and tab_i < len(row) and row[tab_i] is not None)
                else None
            )
            start_d = (
                parse_optional_date(row[start_i], datemode)
                if (start_i is not None and start_i < len(row))
                else None
            )
            end_d = (
                parse_optional_date(row[end_i], datemode)
                if (end_i is not None and end_i < len(row))
                else None
            )

            entry = SpreadsheetTermEntry(
                code=code_val,
                table_code=tab_val or None,
                description=desc_val,
                start_validity=start_d,
                end_validity=end_d,
                source_file=file_path.name,
            )
            index.setdefault(code_val, []).append(entry)
            # Also index stripped leading-zero variant for flexible matching if numeric
            if code_val.isdigit() and code_val.startswith("0"):
                stripped = code_val.lstrip("0")
                if stripped and stripped != code_val:
                    index.setdefault(stripped, []).append(entry)

    return index


def get_cached_file_index(
    file_path: Path,
    *,
    sheet_name: Optional[str] = None,
    header_row_index: Optional[int] = None,
    code_column: Optional[str] = None,
    description_column: Optional[str] = None,
    table_column: Optional[str] = None,
    start_date_column: Optional[str] = None,
    end_date_column: Optional[str] = None,
) -> Dict[str, List[SpreadsheetTermEntry]]:
    stat = file_path.stat()
    config_sig = "|".join(
        str(x or "")
        for x in (
            sheet_name,
            header_row_index,
            code_column,
            description_column,
            table_column,
            start_date_column,
            end_date_column,
        )
    )
    cache_key = (str(file_path.resolve()), stat.st_mtime_ns, stat.st_size, config_sig)

    with _CACHE_LOCK:
        cached = _FILE_INDEX_CACHE.get(cache_key)
        if cached is not None:
            return cached

    built = _build_file_index(
        file_path,
        sheet_name=sheet_name,
        header_row_index=header_row_index,
        code_column=code_column,
        description_column=description_column,
        table_column=table_column,
        start_date_column=start_date_column,
        end_date_column=end_date_column,
    )

    with _CACHE_LOCK:
        if len(_FILE_INDEX_CACHE) >= MAX_CACHED_FILES:
            oldest_key = next(iter(_FILE_INDEX_CACHE))
            _FILE_INDEX_CACHE.pop(oldest_key, None)
        _FILE_INDEX_CACHE[cache_key] = built

    return built


def clear_spreadsheet_cache() -> None:
    with _CACHE_LOCK:
        _FILE_INDEX_CACHE.clear()
