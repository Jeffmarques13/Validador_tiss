from __future__ import annotations

from pathlib import Path

from lxml import etree
from sqlalchemy.orm import Session

from app.db.models import TissComponentVersion
from app.modules.validator_engine.domain import DetectedMetadataDTO, FindingDTO
from app.modules.validator_engine.parser import ParsedXmlDocument


def validate_against_active_xsd(
    doc: ParsedXmlDocument,
    meta: DetectedMetadataDTO,
    db: Session | None,
) -> dict:
    if db is None:
        return {
            "findings": [_catalog_unavailable_finding("Banco de schemas indisponível.")],
            "check_incomplete": True,
        }

    if not meta.normalized_version:
        return {
            "findings": [],
            "check_incomplete": True,
        }

    row = (
        db.query(TissComponentVersion)
        .filter(
            TissComponentVersion.component == meta.component_family,
            TissComponentVersion.version_code == meta.normalized_version,
            TissComponentVersion.status == "ACTIVE",
        )
        .order_by(TissComponentVersion.approved_at.desc())
        .first()
    )
    if row is None:
        return {
            "findings": [
                _catalog_unavailable_finding(
                    f"Não existe schema XSD ativo para TISS {meta.normalized_version} "
                    f"no componente {meta.component_family}."
                )
            ],
            "check_incomplete": True,
        }

    root_xsd = Path(row.schema_directory or "") / (row.root_xsd_filename or "")
    if not root_xsd.is_file():
        return {
            "findings": [
                _catalog_unavailable_finding(
                    f"Os arquivos do schema ativo não foram encontrados em disco: {root_xsd}."
                )
            ],
            "check_incomplete": True,
        }

    try:
        parser = etree.XMLParser(no_network=True, load_dtd=False, resolve_entities=False, huge_tree=False)
        schema_doc = etree.parse(str(root_xsd), parser=parser)
        schema = etree.XMLSchema(schema_doc)
    except (etree.XMLSchemaParseError, etree.XMLSyntaxError, OSError) as exc:
        return {
            "findings": [
                FindingDTO(
                    code="XSD-CATALOG-001",
                    category="ESTRUTURAL",
                    severity="ERRO_CRITICO",
                    rule_violated="Integridade do catálogo oficial de schemas XSD",
                    description=f"O schema XSD ativo não pôde ser compilado: {exc}",
                    explanation="A validação foi bloqueada porque o artefato ativo está inválido ou não pode ser carregado.",
                    suggested_fix="Reinstale o pacote oficial, execute o teste de compilação e apenas depois active a nova versão.",
                    normative_reference="Padrão TISS ANS - Componente de Comunicação/Monitoramento (XSD)",
                )
            ],
            "check_incomplete": True,
        }

    findings = []
    if not schema.validate(doc.tree):
        for error in schema.error_log:
            findings.append(
                FindingDTO(
                    code="XSD-001",
                    category="ESTRUTURAL",
                    severity="ERRO_ESTRUTURAL",
                    rule_violated="Validação contra o schema XSD oficial",
                    description=error.message,
                    explanation="O documento não atende a uma regra estrutural, cardinalidade ou tipo definido pelo XSD oficial.",
                    suggested_fix="Corrija o elemento ou atributo indicado para corresponder ao modelo oficial TISS.",
                    normative_reference=f"Schema XSD oficial TISS {row.version_code}",
                    xml_line=error.line or 1,
                    xml_column=error.column or 1,
                )
            )

    return {
        "findings": findings,
        "schema_version_used": row.version_code,
        "check_incomplete": False,
    }


def _catalog_unavailable_finding(description: str) -> FindingDTO:
    return FindingDTO(
        code="XSD-CATALOG-002",
        category="ESTRUTURAL",
        severity="ALERTA",
        rule_violated="Disponibilidade do catálogo oficial de schemas XSD",
        description=description,
        explanation="Sem o schema oficial ativo, a integridade estrutural completa não pode ser confirmada.",
        suggested_fix="Instale e aprove o pacote XSD oficial correspondente à versão detectada.",
        normative_reference="Padrão TISS ANS - Catálogo de Schemas Ativos",
    )
