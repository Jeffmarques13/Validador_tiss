from __future__ import annotations

from datetime import date
from typing import Optional

from lxml import etree
from sqlalchemy.orm import Session

from app.db.models import TussTableMetadata, TussTerm
from app.modules.validator_engine.detector import local_name
from app.modules.validator_engine.domain import DetectedMetadataDTO, FindingDTO, SeverityType
from app.modules.validator_engine.parser import ParsedXmlDocument

PROCEDURE_CODE_TAG = "codigoProcedimento"
TABLE_CODE_TAG = "codigoTabela"
SERVICE_DATE_TAGS = {
    "dataRealizacao",
    "dataExecucao",
    "dataSolicitacao",
}


def _normalize_table_code(value: Optional[str]) -> Optional[str]:
    if not value or not value.strip().isdigit() or len(value.strip()) > 8:
        return None
    return value.strip().lstrip("0") or "0"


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


def _finding(
    *,
    code: str,
    severity: SeverityType,
    description: str,
    version: Optional[str],
    xml_line: Optional[int],
    procedure_code: Optional[str] = None,
) -> FindingDTO:
    return FindingDTO(
        code=code,
        category="TUSS",
        severity=severity,
        rule_violated="Validação temporal de códigos TUSS",
        description=description,
        explanation="A vigência do código é comparada com a data de realização, execução ou solicitação no XML e com o catálogo ANS carregado.",
        suggested_fix="Confira código, tabela e data do procedimento no pacote TUSS oficial vigente.",
        normative_reference=f"TUSS ANS - Competência {version or 'não carregada'}",
        field_name="codigoProcedimento",
        xml_line=xml_line,
        xpath=f"//procedimentoExecutado[codigoProcedimento='{procedure_code}']" if procedure_code else None,
    )


def validate_tuss_terms(
    doc: ParsedXmlDocument,
    _meta: DetectedMetadataDTO,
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
    incomplete = False
    missing_catalog_tables: dict[str, tuple[int, Optional[int]]] = {}
    table_codes = {
        normalized
        for _, _, table_element in procedures
        if (normalized := _normalize_table_code(table_element.text)) is not None
    }

    if any(_normalize_table_code(table_element.text) is None for _, _, table_element in procedures):
        incomplete = True
        for procedure, code_element, table_element in procedures:
            if _normalize_table_code(table_element.text) is not None:
                continue
            findings.append(
                _finding(
                    code="TUSS-002",
                    severity="ERRO_ESTRUTURAL",
                    description="Código de tabela TUSS ausente ou inválido no procedimento.",
                    version=None,
                    xml_line=code_element.sourceline,
                    procedure_code=(code_element.text or "").strip(),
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

    active_tables = {
        table.table_code: table
        for table in db.query(TussTableMetadata)
        .filter(
            TussTableMetadata.table_code.in_(table_codes or {""}),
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
            and _normalize_table_code(table_element.text) == table_code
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
        normalized_table_code = _normalize_table_code(raw_table_code)
        if normalized_table_code is None:
            continue
        table_code = normalized_table_code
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
                )
            )
            continue

        term = terms_by_table.get(table_code, {}).get(raw_code)
        if term is None:
            findings.append(
                _finding(
                    code="TUSS-001",
                    severity="ALERTA",
                    description=(
                        f"Código {raw_code} não encontrado na tabela TUSS {table_code}, "
                        f"competência {metadata.version_competence}. Pode ser um código próprio "
                        "da operadora ou do prestador; não foi possível confirmar sua validade."
                    ),
                    version=metadata.version_competence,
                    xml_line=code_element.sourceline,
                    procedure_code=raw_code,
                )
            )
            continue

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
                )
            )
            continue

        if (
            (term.start_validity is not None and service_date < term.start_validity)
            or (term.end_validity is not None and service_date > term.end_validity)
        ):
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
        "tuss_competence_used": (
            sorted({table.version_competence for table in active_tables.values()})[-1]
            if active_tables
            else None
        ),
        "check_incomplete": incomplete,
    }
