from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

from app.db.models import TissComponentVersion, TussTableMetadata, TussTerm
from app.modules.catalog import router as catalog_router
from app.modules.tuss_catalog import service as tuss_catalog_service
from app.modules.validator_engine.detector import detect_tiss_metadata
from app.modules.validator_engine.parser import parse_xml_safely
from app.modules.validator_engine.tuss_validator import validate_tuss_terms
from app.modules.version_catalog import service as version_catalog_service


def _create_tuss_package(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    for _ in range(1, 8):
        sheet.append([None] * 6)
    sheet.append(
        [
            "Código do Termo",
            "Termo",
            "Descrição Detalhada",
            "Data de início de vigência",
            "Data de fim de vigência",
            "Data de fim de implantação",
        ]
    )
    sheet.append([10101012, "Consulta em consultório", "", date(2020, 1, 1), None, None])
    workbook_bytes = io.BytesIO()
    workbook.save(workbook_bytes)
    workbook.close()

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "Padrao_TISS/TUSS 22 - PROCEDIMENTOS - VERSAO 202611.xlsx",
            workbook_bytes.getvalue(),
        )


def _create_multitable_tuss_package(path: Path) -> None:
    headers = [
        "Código do Termo",
        "Termo",
        "Data de início de vigência",
        "Data de fim de vigência",
        "Data de fim de implantação",
    ]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for table_code, workbook_name, term_code in (
            ("18", "TUSS 18 - Diarias e Taxas.xlsx", 180001),
            ("19", "TUSS 19 - Materiais - PARTE_1.xlsx", 190001),
            ("19", "TUSS 19 - Materiais - PARTE_2.xlsx", 190002),
            ("20", "TUSS 20 - Medicamentos.xlsx", 200001),
            ("22", "TUSS 22 - Procedimentos.xlsx", 220001),
        ):
            workbook = Workbook()
            sheet = workbook.active
            for _ in range(1, 7):
                sheet.append([None] * 5)
            sheet.append(headers)
            sheet.append([term_code, f"Termo {term_code}", date(2020, 1, 1), None, None])
            workbook_bytes = io.BytesIO()
            workbook.save(workbook_bytes)
            workbook.close()
            archive.writestr(
                f"Padrao_TISS/TUSS {table_code}/{workbook_name}",
                workbook_bytes.getvalue(),
            )


def _procedure_xml(service_date: str | None) -> bytes:
    date_element = (
        f"<ans:dataRealizacao>{service_date}</ans:dataRealizacao>" if service_date else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:procedimentoExecutado>
    <ans:codigoTabela>22</ans:codigoTabela>
    <ans:codigoProcedimento>10101012</ans:codigoProcedimento>
    {date_element}
  </ans:procedimentoExecutado>
</ans:mensagemTISS>
""".encode("utf-8")


def test_local_tuss_package_load_is_idempotent(
    db_session: Session,
    tmp_path: Path,
    monkeypatch,
):
    catalog_dir = tmp_path / "catalog_data" / "tuss"
    downloads_dir = catalog_dir.parent / "official_downloads"
    downloads_dir.mkdir(parents=True)
    _create_tuss_package(downloads_dir / "tuss_conceitos_202611.zip")
    monkeypatch.setattr(
        tuss_catalog_service,
        "get_settings",
        lambda: SimpleNamespace(tuss_catalog_dir=catalog_dir),
    )

    metadata, imported = tuss_catalog_service.load_latest_local_tuss22_catalog(db_session)
    assert imported is True
    assert metadata.version_competence == "2026-11"
    assert metadata.records_count == 1
    assert db_session.query(TussTerm).count() == 1

    same_metadata, imported_again = tuss_catalog_service.load_latest_local_tuss22_catalog(db_session)
    assert same_metadata.id == metadata.id
    assert imported_again is False
    assert same_metadata.is_active is True
    assert db_session.query(TussTableMetadata).filter(TussTableMetadata.is_active.is_(True)).count() == 1
    assert db_session.query(TussTerm).count() == 1


def test_local_tuss_package_imports_tables_19_20_and_22_and_combines_table_19_parts(
    db_session: Session,
    tmp_path: Path,
    monkeypatch,
):
    catalog_dir = tmp_path / "catalog_data" / "tuss"
    downloads_dir = catalog_dir.parent / "official_downloads"
    downloads_dir.mkdir(parents=True)
    _create_multitable_tuss_package(downloads_dir / "tuss_conceitos_202611.zip")
    monkeypatch.setattr(
        tuss_catalog_service,
        "get_settings",
        lambda: SimpleNamespace(tuss_catalog_dir=catalog_dir),
    )

    metadata_rows, imported_tables = tuss_catalog_service.load_latest_local_tuss_catalog(db_session)

    assert {metadata.table_code: metadata.records_count for metadata in metadata_rows} == {
        "18": 1,
        "19": 2,
        "20": 1,
        "22": 1,
    }
    assert set(imported_tables) == {"18", "19", "20", "22"}
    assert db_session.query(TussTerm).count() == 5

    metadata_again, imported_again = tuss_catalog_service.load_latest_local_tuss_catalog(db_session)
    assert {metadata.table_code for metadata in metadata_again} == {"18", "19", "20", "22"}
    assert imported_again == []
    assert db_session.query(TussTerm).count() == 5


def test_tuss_import_endpoint_returns_all_imported_tables(
    client: TestClient,
    admin_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch,
):
    catalog_dir = tmp_path / "catalog_data" / "tuss"
    downloads_dir = catalog_dir.parent / "official_downloads"
    downloads_dir.mkdir(parents=True)
    _create_multitable_tuss_package(downloads_dir / "tuss_conceitos_202611.zip")
    settings = SimpleNamespace(
        tuss_catalog_dir=catalog_dir,
        schemas_catalog_dir=catalog_dir.parent / "schemas",
    )
    monkeypatch.setattr(catalog_router, "get_settings", lambda: settings)
    monkeypatch.setattr(tuss_catalog_service, "get_settings", lambda: settings)

    response = client.post("/api/catalog/tuss/import-local", headers=admin_headers)

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["imported"] is True
    assert {table["table_code"] for table in result["tables"]} == {"18", "19", "20", "22"}
    assert all(table["imported"] for table in result["tables"])


def test_tuss_validator_checks_term_and_temporal_validity(db_session: Session):
    db_session.add(
        TussTableMetadata(
            table_code="22",
            table_name="Procedimentos e eventos em saúde",
            category="PROCEDIMENTOS",
            version_competence="2026-11",
            official_source_url="https://www.gov.br/ans/tuss",
            sha256_hash="a" * 64,
            records_count=1,
            is_active=True,
        )
    )
    db_session.add(
        TussTerm(
            table_code="22",
            term_code="10101012",
            description="Consulta em consultório",
            category="PROCEDIMENTOS",
            start_validity=date(2020, 1, 1),
            end_validity=date(2025, 12, 31),
            competence_version="2026-11",
            official_source="https://www.gov.br/ans/tuss",
        )
    )
    db_session.flush()

    valid_doc = parse_xml_safely(_procedure_xml("2025-12-31"))
    valid_result = validate_tuss_terms(
        valid_doc,
        detect_tiss_metadata(valid_doc.root),
        db_session,
    )
    assert valid_result["check_incomplete"] is False
    assert not valid_result["findings"]

    expired_doc = parse_xml_safely(_procedure_xml("2026-01-01"))
    expired_result = validate_tuss_terms(
        expired_doc,
        detect_tiss_metadata(expired_doc.root),
        db_session,
    )
    assert any(f.code == "TUSS-004" for f in expired_result["findings"])

    undated_doc = parse_xml_safely(_procedure_xml(None))
    undated_result = validate_tuss_terms(
        undated_doc,
        detect_tiss_metadata(undated_doc.root),
        db_session,
    )
    assert undated_result["check_incomplete"] is True
    assert any(f.code == "TUSS-DATE-002" for f in undated_result["findings"])


def test_unknown_tuss_code_is_reported_as_unverified_alert_not_structural_error(
    db_session: Session,
):
    db_session.add(
        TussTableMetadata(
            table_code="22",
            table_name="Procedimentos e eventos em saúde",
            category="PROCEDIMENTOS",
            version_competence="2026-11",
            official_source_url="https://www.gov.br/ans/tuss",
            sha256_hash="b" * 64,
            records_count=1,
            is_active=True,
        )
    )
    db_session.flush()
    xml = _procedure_xml("2025-12-31").replace(b"10101012", b"40712320")
    result = validate_tuss_terms(
        parse_xml_safely(xml),
        detect_tiss_metadata(parse_xml_safely(xml).root),
        db_session,
    )

    unknown_code_finding = next(f for f in result["findings"] if f.code == "TUSS-001")
    assert unknown_code_finding.severity == "ALERTA"
    assert "código próprio" in unknown_code_finding.description
    assert result["check_incomplete"] is False


def test_missing_table_catalog_reports_one_summary_instead_of_one_finding_per_code(
    db_session: Session,
):
    xml = b"""<?xml version="1.0"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:procedimento><ans:codigoTabela>20</ans:codigoTabela><ans:codigoProcedimento>1</ans:codigoProcedimento></ans:procedimento>
  <ans:procedimento><ans:codigoTabela>20</ans:codigoTabela><ans:codigoProcedimento>2</ans:codigoProcedimento></ans:procedimento>
  <ans:procedimento><ans:codigoTabela>20</ans:codigoTabela><ans:codigoProcedimento>3</ans:codigoProcedimento></ans:procedimento>
</ans:mensagemTISS>
"""
    doc = parse_xml_safely(xml)
    result = validate_tuss_terms(doc, detect_tiss_metadata(doc.root), db_session)
    missing_catalog_findings = [
        finding for finding in result["findings"] if finding.code == "TUSS-CATALOG-002"
    ]

    assert result["check_incomplete"] is True
    assert len(missing_catalog_findings) == 1
    assert "3 código(s)" in missing_catalog_findings[0].description


def test_failed_xsd_compilation_cannot_be_activated(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
):
    version = TissComponentVersion(
        component="MONITORAMENTO",
        version_code="01.06.00",
        competence="2025-11",
        official_source_url="https://www.gov.br/ans",
        status="FAILED_COMPILATION",
        notes='{"compile_error": "missing included schema"}',
    )
    db_session.add(version)
    db_session.commit()

    response = client.post(
        f"/api/catalog/xsd/{version.id}/activate",
        headers=admin_headers,
    )
    assert response.status_code == 409
    assert db_session.get(TissComponentVersion, version.id).status == "FAILED_COMPILATION"


def test_admin_can_stage_and_activate_a_compiled_local_xsd(
    client: TestClient,
    admin_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch,
):
    catalog_root = tmp_path / "catalog_data"
    downloads_dir = catalog_root / "official_downloads"
    downloads_dir.mkdir(parents=True)
    with zipfile.ZipFile(downloads_dir / "comunicacao_202611.zip", "w") as archive:
        archive.writestr(
            "040400/tissV4_04_00.xsd",
            """<?xml version="1.0"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas"
           targetNamespace="http://www.ans.gov.br/padroes/tiss/schemas">
  <xs:element name="mensagemTISS" type="xs:string"/>
</xs:schema>
""",
        )
    settings = SimpleNamespace(
        tuss_catalog_dir=catalog_root / "tuss",
        schemas_catalog_dir=catalog_root / "schemas",
        ANS_TISS_PORTAL_URL="https://www.gov.br/ans",
    )
    monkeypatch.setattr(catalog_router, "get_settings", lambda: settings)
    monkeypatch.setattr(version_catalog_service, "get_settings", lambda: settings)

    staged = client.post("/api/catalog/xsd/import-local", headers=admin_headers)
    assert staged.status_code == 200, staged.text
    version = staged.json()["versions"][0]
    assert version["status"] == "STAGING"

    activated = client.post(
        f"/api/catalog/xsd/{version['id']}/activate",
        headers=admin_headers,
    )
    assert activated.status_code == 200
    assert activated.json()["status"] == "ACTIVE"
