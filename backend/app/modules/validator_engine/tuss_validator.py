from __future__ import annotations

import difflib
import re
import unicodedata
from datetime import date
from typing import Optional

from lxml import etree
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models import CustomOperatorCode, OperatorSpreadsheetSource, TussTableMetadata, TussTerm
from app.modules.catalog.spreadsheet_engine import (
    SpreadsheetTermEntry,
    get_cached_file_index,
    resolve_files_for_path,
)
from app.modules.validator_engine.detector import local_name
from app.modules.validator_engine.domain import (
    CodeDivergenceDTO,
    DetectedMetadataDTO,
    FindingDTO,
    SeverityType,
)
from app.modules.validator_engine.parser import ParsedXmlDocument

PROCEDURE_CODE_TAG = "codigoProcedimento"
PROCEDURE_DESC_TAG = "descricaoProcedimento"
TABLE_CODE_TAG = "codigoTabela"
DESCRIPTION_MISMATCH_THRESHOLD = 45
STOP_WORDS = {
    "de", "da", "do", "das", "dos", "em", "na", "no", "nas", "nos", "para", "por",
    "com", "sem", "ou", "e", "a", "o", "as", "os", "um", "uma", "ao", "aos", "pelo", "pela",
}
SERVICE_DATE_TAGS = {
    "dataRealizacao",
    "dataExecucao",
    "dataSolicitacao",
}

# Tabela 87 ANS (Domínio de Tabelas de Referência): tabelas próprias de operadoras/prestadores
# que não possuem catálogo TUSS público oficial.
PROPRIETARY_TABLE_LABELS: dict[str, str] = {
    "0": "Tabela 00 — Tabela Própria das Operadoras",
    "90": "Tabela 90 — Tabela Própria de Pacote Odontológico",
    "98": "Tabela 98 — Tabela Própria de Pacotes",
    "99": "Tabela 99 — Tabela Própria das Operadoras (Legado)",
}


def normalize_table_code(value: Optional[str]) -> Optional[str]:
    if not value or not value.strip().isdigit() or len(value.strip()) > 8:
        return None
    return value.strip().lstrip("0") or "0"


def format_display_table_code(normalized: str) -> str:
    return "00" if normalized == "0" else normalized


def _extract_operator_ans_code(meta: DetectedMetadataDTO) -> Optional[str]:
    for ident in (meta.receiver_identifier, meta.sender_identifier):
        if not ident:
            continue
        m = re.search(r"registroANS\s*:\s*(\d{4,12})", ident, re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def _extract_guide_number(element: etree._Element) -> Optional[str]:
    cur = element
    while cur is not None:
        tag = local_name(cur)
        if tag.startswith("guia"):
            for desc in cur.iter():
                if local_name(desc) == "numeroGuiaPrestador" and desc.text and desc.text.strip():
                    return desc.text.strip()
            break
        cur = cur.getparent()
    return None


def _service_date(procedure: etree._Element) -> tuple[Optional[date], bool]:
    element = procedure
    while element is not None:
        for descendant in element.iter():
            if descendant is element:
                continue
            if local_name(descendant) in SERVICE_DATE_TAGS and descendant.text:
                try:
                    return date.fromisoformat(descendant.text.strip()), True
                except ValueError:
                    return None, False
        element = element.getparent()
    return None, True


def _norm_desc(text: Optional[str]) -> str:
    if not text:
        return ""
    n = unicodedata.normalize("NFKD", text)
    n = "".join(ch for ch in n if not unicodedata.combining(ch))
    n = re.sub(r"[^a-zA-Z0-9\s]", " ", n).lower()
    return " ".join(n.split())


def _significant_tokens(text: str) -> list[str]:
    return [t for t in _norm_desc(text).split() if len(t) >= 3 and t not in STOP_WORDS]


def _description_similarity_pct(a: Optional[str], b: Optional[str]) -> int:
    na, nb = _norm_desc(a), _norm_desc(b)
    if not na or not nb:
        return 100
    if na == nb or na in nb or nb in na:
        return 100
    seq_ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    ta = set(_significant_tokens(na))
    tb = set(_significant_tokens(nb))
    if ta and tb:
        overlap = len(ta & tb) / min(len(ta), len(tb))
        score = max(seq_ratio, (seq_ratio * 0.4) + (overlap * 0.6))
    else:
        score = seq_ratio
    return int(round(score * 100))


def _extract_sibling_description(parent: etree._Element) -> Optional[str]:
    for child in parent:
        if local_name(child) == PROCEDURE_DESC_TAG and child.text and child.text.strip():
            return child.text.strip()
    return None


def _suggest_by_description(
    db: Session,
    table_code: str,
    competence_version: Optional[str],
    xml_desc: Optional[str],
    cache: dict[tuple[str, str], tuple[Optional[str], Optional[str], Optional[str], int]],
) -> tuple[Optional[str], Optional[str], Optional[str], int]:
    """Find best matching active TUSS term by description tokens (cached per table+desc)."""
    if not xml_desc or len(xml_desc.strip()) < 4 or not competence_version:
        return None, None, None, 0

    norm_key = (table_code, _norm_desc(xml_desc))
    if norm_key in cache:
        return cache[norm_key]

    tokens = sorted(set(_significant_tokens(xml_desc)), key=len, reverse=True)
    if not tokens:
        cache[norm_key] = (None, None, None, 0)
        return cache[norm_key]

    # Query using up to 2 longest tokens for fast indexed/narrow scan
    q = db.query(TussTerm).filter(
        TussTerm.table_code == table_code,
        TussTerm.competence_version == competence_version,
        TussTerm.end_validity.is_(None),
        TussTerm.description.ilike(f"%{tokens[0]}%"),
    )
    if len(tokens) >= 2:
        q2 = q.filter(TussTerm.description.ilike(f"%{tokens[1]}%"))
        candidates = q2.limit(40).all()
        if not candidates:
            candidates = q.limit(40).all()
    else:
        candidates = q.limit(40).all()

    best_code: Optional[str] = None
    best_desc: Optional[str] = None
    best_score = 0
    for cand in candidates:
        sc = _description_similarity_pct(xml_desc, cand.description)
        if sc > best_score:
            best_score = sc
            best_code = cand.term_code
            best_desc = cand.description

    if best_score >= 45 and best_code:
        result = (best_code, best_desc, f"TUSS ANS {table_code} ({competence_version})", best_score)
    else:
        result = (None, None, None, 0)

    cache[norm_key] = result
    return result


def _finding(
    *,
    code: str,
    severity: SeverityType,
    description: str,
    version: Optional[str],
    xml_line: Optional[int],
    procedure_code: Optional[str] = None,
    parent_tag: str = "procedimento",
    guide_number: Optional[str] = None,
    explanation: Optional[str] = None,
    suggested_fix: Optional[str] = None,
    normative_reference: Optional[str] = None,
) -> FindingDTO:
    return FindingDTO(
        code=code,
        category="TUSS",
        severity=severity,
        rule_violated="Validação temporal de códigos TUSS e Tabelas de Referência",
        description=description,
        explanation=(
            explanation
            or "A vigência do código é comparada com a data de realização, execução ou solicitação no XML e com o catálogo ANS carregado."
        ),
        suggested_fix=(
            suggested_fix
            or "Confira código, tabela e data do procedimento no pacote TUSS oficial vigente ou cadastre a exceção contratual em 'Códigos Próprios / Exceções'."
        ),
        normative_reference=(
            normative_reference or f"TUSS ANS - Competência {version or 'não carregada'}"
        ),
        guide_number=guide_number,
        field_name="codigoProcedimento",
        xml_line=xml_line,
        xpath=f"//{parent_tag}[codigoProcedimento='{procedure_code}']" if procedure_code else None,
    )


def _load_custom_codes_map(
    db: Session,
    table_codes: set[str],
    operator_ans: Optional[str],
) -> dict[tuple[str, str], CustomOperatorCode]:
    """
    Load active custom/proprietary hospital codes for the detected tables.
    Operator-specific codes take precedence over global (operator_ans_code IS NULL) codes.
    """
    if not table_codes:
        return {}
    expanded_tables = set(table_codes)
    if "0" in expanded_tables:
        expanded_tables.add("00")

    query = db.query(CustomOperatorCode).filter(
        CustomOperatorCode.is_active.is_(True),
        CustomOperatorCode.table_code.in_(expanded_tables),
    )
    if operator_ans:
        query = query.filter(
            or_(
                CustomOperatorCode.operator_ans_code == operator_ans,
                CustomOperatorCode.operator_ans_code.is_(None),
                CustomOperatorCode.operator_ans_code == "",
            )
        )
    else:
        query = query.filter(
            or_(
                CustomOperatorCode.operator_ans_code.is_(None),
                CustomOperatorCode.operator_ans_code == "",
            )
        )

    mapping: dict[tuple[str, str], CustomOperatorCode] = {}
    for row in query.all():
        norm_t = normalize_table_code(row.table_code)
        if norm_t is None:
            continue
        key = (norm_t, row.code.strip())
        existing = mapping.get(key)
        # Operator-specific entry overrides global entry
        if existing is None or (row.operator_ans_code and not existing.operator_ans_code):
            mapping[key] = row
    return mapping


def _load_direct_spreadsheet_sources(
    db: Session,
    operator_ans: Optional[str],
) -> list[OperatorSpreadsheetSource]:
    query = db.query(OperatorSpreadsheetSource).filter(
        OperatorSpreadsheetSource.is_active.is_(True)
    )
    if operator_ans:
        query = query.filter(
            or_(
                OperatorSpreadsheetSource.operator_ans_code == operator_ans,
                OperatorSpreadsheetSource.operator_ans_code.is_(None),
                OperatorSpreadsheetSource.operator_ans_code == "",
            )
        )
    else:
        query = query.filter(
            or_(
                OperatorSpreadsheetSource.operator_ans_code.is_(None),
                OperatorSpreadsheetSource.operator_ans_code == "",
            )
        )
    rows = query.all()
    # Operator-specific sources checked before global sources
    return sorted(rows, key=lambda r: (0 if r.operator_ans_code else 1, r.created_at))


def _lookup_in_direct_sources(
    sources: list[OperatorSpreadsheetSource],
    loaded_indices: dict[str, list[tuple[OperatorSpreadsheetSource, dict[str, list[SpreadsheetTermEntry]]]]],
    table_code: str,
    raw_code: str,
) -> Optional[SpreadsheetTermEntry]:
    if not sources:
        return None
    stripped_code = raw_code.lstrip("0") if raw_code.isdigit() else raw_code

    for src in sources:
        # Check table filter on source
        if src.default_table_code and src.default_table_code != "*":
            src_tab = normalize_table_code(src.default_table_code)
            if src_tab is not None and src_tab != table_code and not src.table_column:
                continue

        if src.id not in loaded_indices:
            per_source: list[tuple[OperatorSpreadsheetSource, dict[str, list[SpreadsheetTermEntry]]]] = []
            try:
                _, files = resolve_files_for_path(src.path)
                for fpath in files:
                    idx = get_cached_file_index(
                        fpath,
                        sheet_name=src.sheet_name,
                        header_row_index=src.header_row_index,
                        code_column=src.code_column,
                        description_column=src.description_column,
                        table_column=src.table_column,
                        start_date_column=src.start_date_column,
                        end_date_column=src.end_date_column,
                    )
                    per_source.append((src, idx))
            except Exception:
                per_source = []
            loaded_indices[src.id] = per_source

        for _, idx_map in loaded_indices[src.id]:
            candidates = idx_map.get(raw_code) or (idx_map.get(stripped_code) if stripped_code else None)
            if not candidates:
                continue
            for entry in candidates:
                if entry.table_code:
                    entry_tab = normalize_table_code(entry.table_code)
                    if entry_tab is not None and entry_tab != table_code:
                        continue
                return entry
    return None


def validate_tuss_terms(
    doc: ParsedXmlDocument,
    meta: DetectedMetadataDTO,
    db: Optional[Session],
) -> dict:
    procedures = []
    for element in doc.root.iter():
        if local_name(element) != PROCEDURE_CODE_TAG:
            continue
        parent = element.getparent()
        if parent is None:
            continue
        table_element = next(
            (child for child in parent if local_name(child) == TABLE_CODE_TAG),
            None,
        )
        if table_element is not None:
            procedures.append((parent, element, table_element))

    if not procedures:
        return {"findings": [], "check_incomplete": False}

    findings: list[FindingDTO] = []
    divergences: list[CodeDivergenceDTO] = []
    desc_suggestion_cache: dict[tuple[str, str], tuple[Optional[str], Optional[str], Optional[str], int]] = {}
    incomplete = False
    missing_catalog_tables: dict[str, tuple[int, Optional[int]]] = {}
    proprietary_unregistered_tables: dict[str, tuple[int, Optional[int]]] = {}
    proprietary_matched_count = 0
    custom_exception_matched_count = 0

    table_codes = {
        normalized
        for _, _, table_element in procedures
        if (normalized := normalize_table_code(table_element.text)) is not None
    }

    if any(normalize_table_code(table_element.text) is None for _, _, table_element in procedures):
        incomplete = True
        for procedure, code_element, table_element in procedures:
            if normalize_table_code(table_element.text) is not None:
                continue
            findings.append(
                _finding(
                    code="TUSS-002",
                    severity="ERRO_ESTRUTURAL",
                    description="Código de tabela TUSS ausente ou inválido no procedimento.",
                    version=None,
                    xml_line=code_element.sourceline,
                    procedure_code=(code_element.text or "").strip(),
                    parent_tag=local_name(procedure),
                    guide_number=_extract_guide_number(procedure),
                )
            )

    if db is None:
        incomplete = True
        findings.append(
            _finding(
                code="TUSS-CATALOG-001",
                severity="ALERTA",
                description="Banco de dados indisponível; não foi possível consultar o catálogo TUSS.",
                version=None,
                xml_line=procedures[0][1].sourceline,
            )
        )
        return {"findings": findings, "check_incomplete": incomplete}

    operator_ans = _extract_operator_ans_code(meta)
    custom_codes_map = _load_custom_codes_map(db, table_codes, operator_ans)
    direct_sources = _load_direct_spreadsheet_sources(db, operator_ans)
    loaded_direct_indices: dict = {}
    direct_source_files_used: set[str] = set()

    official_table_codes = {tc for tc in table_codes if tc not in PROPRIETARY_TABLE_LABELS}
    active_tables = {
        table.table_code: table
        for table in db.query(TussTableMetadata)
        .filter(
            TussTableMetadata.table_code.in_(official_table_codes or {""}),
            TussTableMetadata.is_active.is_(True),
        )
        .all()
    }
    terms_by_table: dict[str, dict[str, TussTerm]] = {}

    for table_code, metadata in active_tables.items():
        procedure_codes = {
            code_element.text.strip()
            for _, code_element, table_element in procedures
            if table_element.text
            and normalize_table_code(table_element.text) == table_code
            and code_element.text
            and code_element.text.strip()
        }
        found_terms: dict[str, TussTerm] = {}
        code_list = sorted(procedure_codes)
        for start in range(0, len(code_list), 500):
            found_terms.update(
                {
                    term.term_code: term
                    for term in db.query(TussTerm)
                    .filter(
                        TussTerm.table_code == table_code,
                        TussTerm.competence_version == metadata.version_competence,
                        TussTerm.term_code.in_(code_list[start : start + 500]),
                    )
                    .all()
                }
            )
        terms_by_table[table_code] = found_terms

    for procedure, code_element, table_element in procedures:
        raw_table_code = (table_element.text or "").strip()
        raw_code = (code_element.text or "").strip()
        normalized_table_code = normalize_table_code(raw_table_code)
        if normalized_table_code is None:
            continue
        table_code = normalized_table_code
        parent_tag = local_name(procedure)
        guide_num = _extract_guide_number(procedure)
        xml_desc = _extract_sibling_description(procedure)

        # 1. Tabelas Próprias da ANS (00, 90, 98, 99) — nunca reprovam por catálogo ausente
        if table_code in PROPRIETARY_TABLE_LABELS:
            if not raw_code:
                findings.append(
                    _finding(
                        code="TUSS-003",
                        severity="ERRO_ESTRUTURAL",
                        description=f"Código ausente para a tabela própria {format_display_table_code(table_code)}.",
                        version=None,
                        xml_line=code_element.sourceline,
                        parent_tag=parent_tag,
                        guide_number=guide_num,
                    )
                )
                continue

            custom_entry = custom_codes_map.get((table_code, raw_code))
            if custom_entry is None:
                direct_entry = _lookup_in_direct_sources(
                    direct_sources, loaded_direct_indices, table_code, raw_code
                )
            else:
                direct_entry = None

            matched_prop = custom_entry or direct_entry
            if matched_prop is not None:
                if direct_entry is not None:
                    direct_source_files_used.add(direct_entry.source_file)
                service_date, date_ok = _service_date(procedure)
                if date_ok and service_date is not None and (
                    (matched_prop.start_validity is not None and service_date < matched_prop.start_validity)
                    or (matched_prop.end_validity is not None and service_date > matched_prop.end_validity)
                ):
                    findings.append(
                        _finding(
                            code="TUSS-PROP-002",
                            severity="ALERTA",
                            description=(
                                f"Código próprio {raw_code} (tabela {format_display_table_code(table_code)}) "
                                f"fora da vigência contratual cadastrada na data {service_date.isoformat()}."
                            ),
                            version="Tabela Própria / Planilha Operadora",
                            xml_line=code_element.sourceline,
                            procedure_code=raw_code,
                            parent_tag=parent_tag,
                            guide_number=guide_num,
                            normative_reference="Tabela 87 ANS (Tabela Própria) + Planilha / Cadastro Interno",
                        )
                    )
                else:
                    proprietary_matched_count += 1
            else:
                cnt, first_line = proprietary_unregistered_tables.get(
                    table_code, (0, code_element.sourceline)
                )
                proprietary_unregistered_tables[table_code] = (cnt + 1, first_line)
            continue

        # 2. Tabelas Oficiais TUSS (18, 19, 20, 22, ...)
        metadata = active_tables.get(table_code)
        if metadata is None:
            incomplete = True
            count, first_line = missing_catalog_tables.get(
                table_code,
                (0, code_element.sourceline),
            )
            missing_catalog_tables[table_code] = (count + 1, first_line)
            continue

        if not raw_code:
            findings.append(
                _finding(
                    code="TUSS-003",
                    severity="ERRO_ESTRUTURAL",
                    description=f"Código TUSS ausente para a tabela {table_code}.",
                    version=metadata.version_competence,
                    xml_line=code_element.sourceline,
                    parent_tag=parent_tag,
                    guide_number=guide_num,
                )
            )
            continue

        term = terms_by_table.get(table_code, {}).get(raw_code)
        if term is None:
            # Verifica exceções cadastradas e planilhas diretas configuradas para esta tabela/operadora
            custom_entry = custom_codes_map.get((table_code, raw_code))
            direct_entry = (
                _lookup_in_direct_sources(
                    direct_sources, loaded_direct_indices, table_code, raw_code
                )
                if custom_entry is None
                else None
            )
            matched_exc = custom_entry or direct_entry
            if matched_exc is not None:
                if direct_entry is not None:
                    direct_source_files_used.add(direct_entry.source_file)
                service_date, date_ok = _service_date(procedure)
                if date_ok and service_date is not None and (
                    (matched_exc.start_validity is not None and service_date < matched_exc.start_validity)
                    or (matched_exc.end_validity is not None and service_date > matched_exc.end_validity)
                ):
                    findings.append(
                        _finding(
                            code="TUSS-PROP-002",
                            severity="ALERTA",
                            description=(
                                f"Código de exceção {raw_code} (tabela {table_code}) está fora da vigência "
                                f"contratual cadastrada na data {service_date.isoformat()}."
                            ),
                            version=metadata.version_competence,
                            xml_line=code_element.sourceline,
                            procedure_code=raw_code,
                            parent_tag=parent_tag,
                            guide_number=guide_num,
                            normative_reference="Cadastro de Códigos Próprios / Planilha Direta da Operadora",
                        )
                    )
                else:
                    custom_exception_matched_count += 1
                continue

            sugg_code, sugg_desc, sugg_src, sugg_score = _suggest_by_description(
                db, table_code, metadata.version_competence, xml_desc, desc_suggestion_cache
            )
            divergences.append(
                CodeDivergenceDTO(
                    table_code=table_code,
                    divergence_type="CODE_NOT_FOUND",
                    xml_code=raw_code,
                    xml_description=xml_desc,
                    suggested_code=sugg_code,
                    suggested_description=sugg_desc,
                    suggested_source=sugg_src,
                    similarity_score=sugg_score,
                    guide_number=guide_num,
                    xml_line=code_element.sourceline,
                    operator_ans_code=operator_ans,
                )
            )
            findings.append(
                _finding(
                    code="TUSS-001",
                    severity="ALERTA",
                    description=(
                        f"Código {raw_code} não encontrado na tabela TUSS {table_code}, "
                        f"competência {metadata.version_competence}. Pode ser um código próprio "
                        "ou contratual da operadora."
                    ),
                    version=metadata.version_competence,
                    xml_line=code_element.sourceline,
                    procedure_code=raw_code,
                    parent_tag=parent_tag,
                    guide_number=guide_num,
                    suggested_fix=(
                        (
                            f"Sugestão encontrada pela descrição: código {sugg_code} ({sugg_desc}) [{sugg_score}%]. "
                            "Revise na aba 'Revisão Código × Descrição' para aceitar ou rejeitar o ajuste."
                        )
                        if sugg_code
                        else (
                            f"Se o código {raw_code} for autorizado em contrato pela operadora"
                            + (f" (ANS {operator_ans})" if operator_ans else "")
                            + f", cadastre-o em 'Catálogo → Códigos Próprios / Exceções' na tabela {table_code}; caso contrário, substitua pelo código TUSS oficial."
                        )
                    ),
                )
            )
            continue

        # Comparação Código × Descrição (quando código existe na TUSS oficial)
        if xml_desc and len(xml_desc) >= 5 and term.description:
            sim_pct = _description_similarity_pct(xml_desc, term.description)
            if sim_pct < DESCRIPTION_MISMATCH_THRESHOLD:
                divergences.append(
                    CodeDivergenceDTO(
                        table_code=table_code,
                        divergence_type="DESCRIPTION_MISMATCH",
                        xml_code=raw_code,
                        xml_description=xml_desc,
                        suggested_code=raw_code,
                        suggested_description=term.description,
                        suggested_source=f"TUSS ANS {table_code} ({metadata.version_competence})",
                        similarity_score=sim_pct,
                        guide_number=guide_num,
                        xml_line=code_element.sourceline,
                        operator_ans_code=operator_ans,
                    )
                )
                findings.append(
                    _finding(
                        code="TUSS-DESC-001",
                        severity="ALERTA",
                        description=(
                            f"Divergência de descrição para o código {raw_code} (tabela {table_code}): "
                            f"XML informa '{xml_desc[:70]}', mas a TUSS oficial descreve '{term.description[:70]}' "
                            f"(similaridade {sim_pct}%)."
                        ),
                        version=metadata.version_competence,
                        xml_line=code_element.sourceline,
                        procedure_code=raw_code,
                        parent_tag=parent_tag,
                        guide_number=guide_num,
                        explanation="A descrição enviada no XML difere substancialmente da nomenclatura oficial do código TUSS, indicando possível troca de código no ERP.",
                        suggested_fix="Abra a aba 'Revisão Código × Descrição' para aceitar o ajuste ou rejeitar e enviar solicitação de correção ao TI/Cadastro.",
                    )
                )

        service_date, date_well_formed = _service_date(procedure)
        if not date_well_formed:
            incomplete = True
            findings.append(
                _finding(
                    code="TUSS-DATE-001",
                    severity="ALERTA",
                    description=f"A data de atendimento associada ao código TUSS {raw_code} possui formato inválido.",
                    version=metadata.version_competence,
                    xml_line=code_element.sourceline,
                    procedure_code=raw_code,
                    parent_tag=parent_tag,
                    guide_number=guide_num,
                )
            )
            continue
        if service_date is None:
            incomplete = True
            findings.append(
                _finding(
                    code="TUSS-DATE-002",
                    severity="ALERTA",
                    description=f"Não foi encontrada data de realização/execução/solicitação para validar a vigência do código TUSS {raw_code}.",
                    version=metadata.version_competence,
                    xml_line=code_element.sourceline,
                    procedure_code=raw_code,
                    parent_tag=parent_tag,
                    guide_number=guide_num,
                )
            )
            continue

        if (
            (term.start_validity is not None and service_date < term.start_validity)
            or (term.end_validity is not None and service_date > term.end_validity)
        ):
            sugg_code, sugg_desc, sugg_src, sugg_score = _suggest_by_description(
                db, table_code, metadata.version_competence, xml_desc or term.description, desc_suggestion_cache
            )
            divergences.append(
                CodeDivergenceDTO(
                    table_code=table_code,
                    divergence_type="CODE_EXPIRED",
                    xml_code=raw_code,
                    xml_description=xml_desc or term.description,
                    suggested_code=sugg_code,
                    suggested_description=sugg_desc,
                    suggested_source=sugg_src,
                    similarity_score=sugg_score,
                    guide_number=guide_num,
                    xml_line=code_element.sourceline,
                    operator_ans_code=operator_ans,
                )
            )
            findings.append(
                _finding(
                    code="TUSS-004",
                    severity="ERRO_ESTRUTURAL",
                    description=(
                        f"Código TUSS {raw_code} fora de vigência na data {service_date.isoformat()}; "
                        f"vigência cadastrada de {term.start_validity or 'início não informado'} "
                        f"até {term.end_validity or 'sem data final'}."
                    ),
                    version=metadata.version_competence,
                    xml_line=code_element.sourceline,
                    procedure_code=raw_code,
                    parent_tag=parent_tag,
                    guide_number=guide_num,
                )
            )

    # Resumos informativos para Tabelas Próprias (00, 90, 98, 99) e Exceções Cadastradas
    for table_code, (count, first_line) in sorted(proprietary_unregistered_tables.items()):
        label = PROPRIETARY_TABLE_LABELS[table_code]
        findings.append(
            _finding(
                code="TUSS-PROP-001",
                severity="INFORMACAO",
                description=(
                    f"{label}: {count} item(ns) com código próprio identificado(s). "
                    "Códigos próprios de operadora/prestador não integram o catálogo TUSS público e não reprovam o XML."
                ),
                version="Tabela 87 ANS",
                xml_line=first_line,
                explanation=(
                    "De acordo com a Tabela 87 da ANS (Domínio de Tabelas de Referência), as tabelas 00, 90, 98 e 99 "
                    "destinam-se a códigos próprios negociados entre prestador e operadora."
                ),
                suggested_fix=(
                    "Opcionalmente, cadastre os códigos próprios desta operadora em 'Catálogo → Códigos Próprios / Exceções' "
                    "para validar vigência contratual."
                ),
                normative_reference="Padrão TISS ANS - Tabela 87 (Domínio de Tabelas de Referência)",
            )
        )

    if proprietary_matched_count > 0 or custom_exception_matched_count > 0:
        files_note = (
            f" Planilha(s) consultada(s) diretamente: {', '.join(sorted(direct_source_files_used))}."
            if direct_source_files_used
            else ""
        )
        findings.append(
            _finding(
                code="TUSS-PROP-MATCH",
                severity="INFORMACAO",
                description=(
                    f"Base de Códigos Próprios / Planilhas de Operadoras aplicada: "
                    f"{proprietary_matched_count} item(ns) de tabela própria e "
                    f"{custom_exception_matched_count} exceção(ões) contratual(is) em tabelas oficiais validados com sucesso.{files_note}"
                ),
                version="Cadastro / Planilha Direta",
                xml_line=1,
                explanation="Os códigos foram localizados na base de exceções ou consultados diretamente na pasta/planilha Excel configurada para a operadora.",
                suggested_fix="Nenhuma ação necessária.",
                normative_reference="Cadastro de Códigos Próprios / Direcionamento de Planilha por Operadora",
            )
        )

    for table_code, (count, first_line) in sorted(missing_catalog_tables.items()):
        findings.append(
            _finding(
                code="TUSS-CATALOG-002",
                severity="ALERTA",
                description=(
                    f"Não há catálogo TUSS ativo carregado para a tabela {table_code}; "
                    f"{count} código(s) não foram validados."
                ),
                version=None,
                xml_line=first_line,
            )
        )

    return {
        "findings": findings,
        "divergences": divergences,
        "tuss_competence_used": (
            sorted({table.version_competence for table in active_tables.values()})[-1]
            if active_tables
            else None
        ),
        "check_incomplete": incomplete,
    }
