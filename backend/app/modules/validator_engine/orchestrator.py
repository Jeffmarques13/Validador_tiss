from __future__ import annotations

from typing import Callable, List, Optional

from sqlalchemy.orm import Session

from app.core.security import compute_sha256
from app.modules.validator_engine.detector import OFFICIAL_TISS_NAMESPACE, detect_tiss_metadata
from app.modules.validator_engine.domain import (
    DetectedMetadataDTO,
    FindingDTO,
    GuideSummaryDTO,
    ValidationOutcomeDTO,
    ValidationStatusType,
)
from app.modules.validator_engine.parser import (
    ParsedXmlDocument,
    XmlMalformedError,
    XmlSecurityViolationError,
    parse_xml_safely,
)

# Pluggable pipeline step signature for Phases 4, 5, and 6
PipelineValidatorFn = Callable[
    [ParsedXmlDocument, DetectedMetadataDTO, Optional[Session]],
    dict,
]

_REGISTERED_VALIDATORS: List[PipelineValidatorFn] = []


def register_validator_step(step_fn: PipelineValidatorFn) -> None:
    if step_fn not in _REGISTERED_VALIDATORS:
        _REGISTERED_VALIDATORS.append(step_fn)


def run_validation_pipeline(
    raw_bytes: bytes,
    *,
    db: Optional[Session] = None,
    max_size_bytes: int = 50 * 1024 * 1024,
) -> ValidationOutcomeDTO:
    """
    Execute the full decoupled TISS XML validation pipeline:
    1. Security & Well-Formedness XML parsing (XXE, Billion Laughs, Encoding, Magic Bytes)
    2. Automatic TISS Version, Namespace, Message Type & Guide Metadata Detection
    3. Registered modular validators (Catalog/XSD, Temporal TUSS, Financial Decimal, Complementary Guide Rules)
    4. Strict honest classification (never 'APROVADO' if any mandatory check could not run)
    """
    try:
        doc = parse_xml_safely(raw_bytes, max_size_bytes=max_size_bytes)
    except XmlSecurityViolationError as exc:
        empty_meta = DetectedMetadataDTO(
            root_localname="BLOQUEADO",
            namespace_uri=None,
            schema_location_hint=None,
            raw_version=None,
            normalized_version=None,
            component_family="DESCONHECIDO",
            transaction_type=None,
            message_type="Arquivo Bloqueado por Segurança",
            primary_guide_type=None,
        )
        return ValidationOutcomeDTO(
            encoding_detected="DESCONHECIDO",
            metadata=empty_meta,
            schema_version_used=None,
            tuss_competence_used=None,
            status="REPROVADO",
            all_checks_executed=False,
            calculated_total_value=None,
            findings=[
                FindingDTO(
                    code=exc.code,
                    category="SEGURANCA",
                    severity="ERRO_CRITICO",
                    rule_violated="Segurança de Processamento XML / Prevenção XXE & DoS",
                    description=exc.message,
                    explanation=(
                        "O arquivo contém construções proibidas (como entidades externas, DTD, "
                        "assinatura binária ou expansão excessiva) e foi bloqueado preventivamente."
                    ),
                    suggested_fix="Gere o arquivo XML puro conforme o Componente de Comunicação do Padrão TISS da ANS, sem declarações DOCTYPE ou ENTITY.",
                    normative_reference=exc.normative_ref,
                    xml_line=1,
                    xml_column=1,
                )
            ],
        )
    except XmlMalformedError as exc:
        empty_meta = DetectedMetadataDTO(
            root_localname="MALFORMADO",
            namespace_uri=None,
            schema_location_hint=None,
            raw_version=None,
            normalized_version=None,
            component_family="DESCONHECIDO",
            transaction_type=None,
            message_type="XML Malformado",
            primary_guide_type=None,
        )
        return ValidationOutcomeDTO(
            encoding_detected="UTF-8",
            metadata=empty_meta,
            schema_version_used=None,
            tuss_competence_used=None,
            status="REPROVADO",
            all_checks_executed=False,
            calculated_total_value=None,
            findings=[
                FindingDTO(
                    code="XML-001",
                    category="ESTRUTURAL",
                    severity="ERRO_ESTRUTURAL",
                    rule_violated="XML Bem Formado (W3C XML 1.0)",
                    description=f"Erro sintático na estrutura do XML: {exc.message}",
                    explanation=(
                        "O documento não é um XML bem formado (tags não fechadas, caracteres "
                        "inválidos não escapados como '&' ou estrutura truncada)."
                    ),
                    suggested_fix="Corrija a sintaxe XML na linha/coluna indicada e garanta o fechamento correto de todas as tags.",
                    normative_reference="Padrão TISS ANS - Componente de Comunicação (W3C XML 1.0)",
                    xml_line=exc.line,
                    xml_column=exc.column,
                )
            ],
        )

    meta = detect_tiss_metadata(doc.root)
    findings: List[FindingDTO] = []
    guides: List[GuideSummaryDTO] = []
    divergences = []
    schema_version_used: Optional[str] = None
    tuss_competence_used: Optional[str] = None
    calculated_total_value = meta.informed_total_value
    all_checks_executed = True
    suggested_xml_bytes: Optional[bytes] = None
    suggested_changes_summary = []

    # Baseline Namespace Check
    if meta.namespace_uri != OFFICIAL_TISS_NAMESPACE:
        findings.append(
            FindingDTO(
                code="XML-NS-001",
                category="ESTRUTURAL",
                severity="ERRO_ESTRUTURAL",
                rule_violated="Namespace Oficial do Padrão TISS ANS",
                description=(
                    f"Namespace inválido ou ausente no elemento raiz ('{meta.namespace_uri or 'ausente'}'). "
                    f"Esperado: '{OFFICIAL_TISS_NAMESPACE}'."
                ),
                explanation=(
                    "Toda mensagem eletrônica do Padrão TISS deve declarar o namespace oficial da ANS "
                    "para permitir a validação contra os schemas XSD correspondentes."
                ),
                suggested_fix=f'Declare xmlns:ans="{OFFICIAL_TISS_NAMESPACE}" no elemento raiz da mensagem.',
                normative_reference="Padrão TISS ANS - Componente de Comunicação (Schemas XSD)",
                field_name=meta.root_localname,
                xpath=f"/{meta.root_localname}",
                xml_line=doc.root.sourceline or 1,
                xml_column=1,
            )
        )

    if not meta.normalized_version:
        all_checks_executed = False
        findings.append(
            FindingDTO(
                code="VER-001",
                category="ESTRUTURAL",
                severity="ERRO_ESTRUTURAL",
                rule_violated="Identificação Obrigatória da Versão do Padrão TISS",
                description="Não foi possível identificar a versão do Padrão TISS (<Padrao> ou <versaoPadrao>) no cabeçalho do XML.",
                explanation=(
                    "Sem a tag de versão do padrão no bloco <cabecalho>, a operadora e o validador "
                    "não podem determinar o schema XSD oficial aplicável."
                ),
                suggested_fix="Preencha o elemento <ans:Padrao> (TISS 4.x/3.05) ou <ans:versaoPadrao> dentro de <ans:cabecalho>.",
                normative_reference="Padrão TISS ANS - Componente de Comunicação (Cabeçalho da Mensagem)",
                field_name="cabecalho/Padrao",
                xpath=f"/{meta.root_localname}/cabecalho",
                xml_line=doc.root.sourceline or 1,
            )
        )

    if not _REGISTERED_VALIDATORS:
        all_checks_executed = False
        findings.append(
            FindingDTO(
                code="ENG-INIT-001",
                category="ESTRUTURAL",
                severity="ALERTA",
                rule_violated="Cobertura Completa dos Motores XSD e TUSS",
                description="Leitura e extração de metadados concluída, porém os validadores XSD/TUSS ainda não foram carregados.",
                explanation="Conforme diretriz de integridade, nenhum arquivo é classificado como Aprovado sem execução integral de XSD e TUSS.",
                suggested_fix="Ative o catálogo de schemas XSD e tabelas TUSS oficiais da ANS.",
                normative_reference="Critério de Integridade do Motor de Validação TISS",
            )
        )
    else:
        for step_fn in _REGISTERED_VALIDATORS:
            step_res = step_fn(doc, meta, db)
            if step_res.get("findings"):
                findings.extend(step_res["findings"])
            if step_res.get("divergences"):
                divergences.extend(step_res["divergences"])
            if step_res.get("guides"):
                guides = step_res["guides"]
            if step_res.get("schema_version_used"):
                schema_version_used = step_res["schema_version_used"]
            if step_res.get("tuss_competence_used"):
                tuss_competence_used = step_res["tuss_competence_used"]
            if "calculated_total_value" in step_res and step_res["calculated_total_value"] is not None:
                calculated_total_value = step_res["calculated_total_value"]
            if step_res.get("check_incomplete"):
                all_checks_executed = False
            if step_res.get("suggested_xml_bytes"):
                suggested_xml_bytes = step_res["suggested_xml_bytes"]
            if step_res.get("suggested_changes_summary"):
                suggested_changes_summary.extend(step_res["suggested_changes_summary"])

    # Informational finding documenting detected version & schema used
    findings.append(
        FindingDTO(
            code="INFO-VER-001",
            category="CATALOGO",
            severity="INFORMACAO",
            rule_violated="Rastreabilidade de Versão e Schema",
            description=(
                f"Versão identificada: TISS {meta.raw_version or 'Não identificada'} | "
                f"Tipo: {meta.message_type}"
                + (f" ({meta.primary_guide_type})" if meta.primary_guide_type else "")
                + f" | Schema utilizado: {schema_version_used or 'Não aplicado'}."
            ),
            explanation="Registro informativo da versão do padrão e artefatos oficiais utilizados nesta auditoria.",
            suggested_fix="Nenhuma ação necessária.",
            normative_reference="Padrão TISS ANS - Histórico de Versões dos Componentes",
            xml_line=1,
        )
    )

    # Strict Classification Policy:
    # - Any ERRO_CRITICO or ERRO_ESTRUTURAL, OR all_checks_executed == False -> REPROVADO
    # - Zero errors, all_checks_executed == True, >=1 ALERTA -> APROVADO_COM_ALERTAS
    # - Zero errors, zero warnings, all_checks_executed == True -> APROVADO
    has_blocking_error = any(
        f.severity in ("ERRO_CRITICO", "ERRO_ESTRUTURAL") for f in findings
    )
    has_warning = any(f.severity == "ALERTA" for f in findings)

    if has_blocking_error or not all_checks_executed:
        final_status: ValidationStatusType = "REPROVADO"
    elif has_warning:
        final_status = "APROVADO_COM_ALERTAS"
    else:
        final_status = "APROVADO"

    # Update findings_count per guide if guide summaries were generated
    if guides:
        guide_finding_counts = {}
        for f in findings:
            if f.guide_number and f.severity != "INFORMACAO":
                guide_finding_counts[f.guide_number] = guide_finding_counts.get(f.guide_number, 0) + 1
        for g in guides:
            g.findings_count = guide_finding_counts.get(g.guide_number, 0)

    return ValidationOutcomeDTO(
        encoding_detected=doc.declared_encoding,
        metadata=meta,
        schema_version_used=schema_version_used,
        tuss_competence_used=tuss_competence_used,
        status=final_status,
        all_checks_executed=all_checks_executed,
        calculated_total_value=calculated_total_value,
        guides=guides,
        findings=findings,
        divergences=divergences,
        suggested_xml_bytes=suggested_xml_bytes,
        suggested_changes_summary=suggested_changes_summary,
    )
