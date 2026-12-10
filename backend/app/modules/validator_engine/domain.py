from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Dict, List, Literal, Optional

SeverityType = Literal["ERRO_CRITICO", "ERRO_ESTRUTURAL", "ALERTA", "INFORMACAO"]
ValidationStatusType = Literal["APROVADO", "APROVADO_COM_ALERTAS", "REPROVADO"]


@dataclass
class FindingDTO:
    code: str
    category: str
    severity: SeverityType
    rule_violated: str
    description: str
    explanation: str
    suggested_fix: str
    normative_reference: str
    guide_number: Optional[str] = None
    field_name: Optional[str] = None
    xpath: Optional[str] = None
    xml_line: Optional[int] = None
    xml_column: Optional[int] = None


@dataclass
class GuideSummaryDTO:
    guide_number: str
    guide_type: str
    operator_guide_number: Optional[str] = None
    beneficiary_card_masked: Optional[str] = None
    execution_date: Optional[date] = None
    procedures_count: int = 0
    informed_procedures_value: Decimal = Decimal("0.00")
    informed_dailies_value: Decimal = Decimal("0.00")
    informed_fees_value: Decimal = Decimal("0.00")
    informed_materials_value: Decimal = Decimal("0.00")
    informed_medications_value: Decimal = Decimal("0.00")
    informed_opme_value: Decimal = Decimal("0.00")
    informed_gases_value: Decimal = Decimal("0.00")
    informed_total_value: Decimal = Decimal("0.00")
    calculated_total_value: Decimal = Decimal("0.00")
    has_divergence: bool = False
    findings_count: int = 0


@dataclass
class DetectedMetadataDTO:
    root_localname: str
    namespace_uri: Optional[str]
    schema_location_hint: Optional[str]
    raw_version: Optional[str]
    normalized_version: Optional[str]
    component_family: str  # COMUNICACAO | MONITORAMENTO | DESCONHECIDO
    transaction_type: Optional[str]
    message_type: str
    primary_guide_type: Optional[str]
    guide_types_found: List[str] = field(default_factory=list)
    lot_number: Optional[str] = None
    sender_identifier: Optional[str] = None
    receiver_identifier: Optional[str] = None
    guides_count: int = 0
    informed_total_value: Optional[Decimal] = None
    epilogue_hash_informed: Optional[str] = None
    has_digital_signature: bool = False


@dataclass
class CodeDivergenceDTO:
    table_code: str
    divergence_type: str  # DESCRIPTION_MISMATCH | CODE_NOT_FOUND | CODE_EXPIRED
    xml_code: str
    xml_description: Optional[str] = None
    suggested_code: Optional[str] = None
    suggested_description: Optional[str] = None
    suggested_source: Optional[str] = None
    similarity_score: int = 0
    guide_number: Optional[str] = None
    xml_line: Optional[int] = None
    operator_ans_code: Optional[str] = None


@dataclass
class ValidationOutcomeDTO:
    encoding_detected: str
    metadata: DetectedMetadataDTO
    schema_version_used: Optional[str]
    tuss_competence_used: Optional[str]
    status: ValidationStatusType
    all_checks_executed: bool
    calculated_total_value: Optional[Decimal]
    guides: List[GuideSummaryDTO] = field(default_factory=list)
    findings: List[FindingDTO] = field(default_factory=list)
    divergences: List[CodeDivergenceDTO] = field(default_factory=list)
    suggested_xml_bytes: Optional[bytes] = None
    suggested_changes_summary: List[Dict[str, str]] = field(default_factory=list)
