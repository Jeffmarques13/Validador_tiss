from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel


class FindingRead(BaseModel):
    id: str
    code: str
    category: str
    severity: str
    guide_number: Optional[str] = None
    field_name: Optional[str] = None
    xpath: Optional[str] = None
    xml_line: Optional[int] = None
    xml_column: Optional[int] = None
    rule_violated: str
    description: str
    explanation: str
    suggested_fix: str
    normative_reference: str

    model_config = {"from_attributes": True}


class GuideSummaryRead(BaseModel):
    id: str
    guide_number: str
    operator_guide_number: Optional[str] = None
    guide_type: str
    beneficiary_card_masked: Optional[str] = None
    execution_date: Optional[date] = None
    procedures_count: int
    informed_procedures_value: Decimal
    informed_dailies_value: Decimal
    informed_fees_value: Decimal
    informed_materials_value: Decimal
    informed_medications_value: Decimal
    informed_opme_value: Decimal
    informed_gases_value: Decimal
    informed_total_value: Decimal
    calculated_total_value: Decimal
    has_divergence: bool
    findings_count: int

    model_config = {"from_attributes": True}


class ValidationJobSummaryRead(BaseModel):
    id: str
    batch_id: Optional[str] = None
    operator_registration_number: Optional[str] = None
    operator_name: Optional[str] = None
    original_filename: str
    file_size_bytes: int
    file_sha256: str
    encoding_detected: str
    is_purged: bool
    detected_tiss_version: Optional[str] = None
    schema_version_used: Optional[str] = None
    tuss_competence_used: Optional[str] = None
    message_type: str
    guide_type: Optional[str] = None
    lot_number: Optional[str] = None
    guides_count: int
    informed_total_value: Optional[Decimal] = None
    calculated_total_value: Optional[Decimal] = None
    status: str
    all_checks_executed: bool
    critical_errors_count: int
    structural_errors_count: int
    warnings_count: int
    infos_count: int
    imported_at: datetime


class ValidationJobDetailRead(ValidationJobSummaryRead):
    retention_expires_at: Optional[datetime] = None
    sender_identifier: Optional[str] = None
    receiver_identifier: Optional[str] = None
    completed_at: Optional[datetime] = None
    has_suggested_copy: bool = False
    suggested_fixes: List[dict] = []
    guides: List[GuideSummaryRead] = []
    findings: List[FindingRead] = []


class BatchUploadResponse(BaseModel):
    batch_id: str
    batch_name: str
    source_type: str
    total_files: int
    approved_count: int
    warning_count: int
    rejected_count: int
    jobs: List[ValidationJobSummaryRead]


class PaginatedValidationsResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[ValidationJobSummaryRead]


class XmlContentResponse(BaseModel):
    job_id: str
    original_filename: str
    encoding: str
    total_lines: int
    xml_text: str
    is_suggested_copy: bool = False
