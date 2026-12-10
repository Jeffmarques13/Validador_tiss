from __future__ import annotations

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import (
    AnsOperator,
    AuditLog,
    ValidationBatch,
    ValidationFinding,
    ValidationGuideSummary,
    ValidationJob,
)
from app.modules.catalog import router as catalog_router
from app.modules.version_catalog import service as version_catalog_service

SAMPLE_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:identificacaoTransacao><ans:tipoTransacao>ENVIO_LOTE_GUIAS</ans:tipoTransacao></ans:identificacaoTransacao>
    <ans:origem><ans:identificacaoPrestador><ans:CNPJ>12345678000195</ans:CNPJ></ans:identificacaoPrestador></ans:origem>
    <ans:destino><ans:registroANS>123456</ans:registroANS></ans:destino>
    <ans:Padrao>4.03.00</ans:Padrao>
  </ans:cabecalho>
  <ans:prestadorParaOperadora>
    <ans:loteGuias>
      <ans:numeroLote>20261001</ans:numeroLote>
      <ans:guiasTISS>
        <ans:guiaSP-SADT>
          <ans:cabecalhoGuia><ans:numeroGuiaPrestador>GUIA-001</ans:numeroGuiaPrestador></ans:cabecalhoGuia>
        </ans:guiaSP-SADT>
      </ans:guiasTISS>
    </ans:loteGuias>
  </ans:prestadorParaOperadora>
</ans:mensagemTISS>
"""

HISTORY_HTML = """<table>
<thead><tr><th>Competência</th><th>Publicação</th><th>Início de vigência</th>
<th>Limite de implantação</th><th>Organizacional</th><th>Conteúdo e estrutura</th>
<th>Representação de conceitos</th><th>Segurança e privacidade</th><th>Comunicação</th></tr></thead>
<tbody><tr><td>jan/2025</td><td>01/01/2025</td><td>01/01/2025</td>
<td>01/02/2025</td><td>4.02.00</td><td>4.02.00</td><td>4.02.00</td>
<td>4.02.00</td><td>04.02.00</td></tr></tbody></table>
""".encode("utf-8")


def _historical_package() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "040200/tissV4_02_00.xsd",
            """<?xml version="1.0"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           targetNamespace="http://www.ans.gov.br/padroes/tiss/schemas">
  <xs:element name="mensagemTISS" type="xs:string"/>
</xs:schema>
""",
        )
    return output.getvalue()


def test_historical_package_is_downloaded_and_staged_from_official_sources(
    client: TestClient,
    admin_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch,
):
    history_url = "https://www.gov.br/ans/history"
    portal_url = "https://www.gov.br/ans/tiss"
    page_url = f"{portal_url}/padrao-tiss-janeiro-2025"
    package_url = "https://dadosabertos.ans.gov.br/FTP/PDA/PadroTISSComunicacao_202501.zip"
    competence_html = (
        f'<a href="{package_url}">Componente de comunicação</a>'.encode("utf-8")
    )
    package_bytes = _historical_package()

    async def fetch(url: str, *, max_bytes: int) -> bytes:
        if url == history_url:
            return HISTORY_HTML
        if url == page_url:
            return competence_html
        if url == package_url:
            return package_bytes
        raise AssertionError(f"Unexpected official URL: {url}")

    settings = SimpleNamespace(
        ANS_TISS_HISTORY_URL=history_url,
        ANS_TISS_PORTAL_URL=portal_url,
        tuss_catalog_dir=tmp_path / "catalog" / "tuss",
        schemas_catalog_dir=tmp_path / "catalog" / "schemas",
    )
    monkeypatch.setattr(catalog_router, "_fetch_official_bytes", fetch)
    monkeypatch.setattr(catalog_router, "get_settings", lambda: settings)
    monkeypatch.setattr(version_catalog_service, "get_settings", lambda: settings)

    history = client.get("/api/catalog/xsd/history", headers=admin_headers)
    assert history.status_code == 200, history.text
    assert history.json()["competences"][0]["communication_versions"] == ["04.02.00"]

    response = client.post(
        "/api/catalog/xsd/history/2025-01/download",
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["versions"][0]["version_code"] == "04.02.00"
    assert response.json()["versions"][0]["status"] == "STAGING"
    assert (tmp_path / "catalog" / "official_downloads" / "comunicacao_202501.zip").exists()

    version_id = response.json()["versions"][0]["id"]
    activated = client.post(
        f"/api/catalog/xsd/{version_id}/activate",
        headers=admin_headers,
    )
    assert activated.status_code == 200, activated.text
    validated = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[
            ("files", ("historico.xml", SAMPLE_XML.replace(b"4.03.00", b"4.02.00"), "application/xml"))
        ],
    )
    assert validated.status_code == 201, validated.text
    assert validated.json()["jobs"][0]["schema_version_used"] == "04.02.00"
    deleted = client.delete(
        f"/api/validations/{validated.json()['jobs'][0]['id']}",
        headers=admin_headers,
    )
    assert deleted.status_code == 200, deleted.text


def test_operator_refresh_maps_registration_to_trade_name_and_validation(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
    monkeypatch,
):
    csv_bytes = (
        b"REGISTRO_OPERADORA;CNPJ;RAZAO_SOCIAL;NOME_FANTASIA\n"
        b'"123456";"12345678000195";"Operadora Exemplo Ltda";"Saude Exemplo"\n'
    )

    async def fetch(_url: str, *, max_bytes: int) -> bytes:
        return csv_bytes

    monkeypatch.setattr(catalog_router, "_fetch_official_bytes", fetch)
    refreshed = client.post("/api/catalog/operators/refresh", headers=admin_headers)
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["count"] == 1
    assert db_session.get(AnsOperator, "123456").display_name == "Saude Exemplo"

    uploaded = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("operadora.xml", SAMPLE_XML, "application/xml"))],
    )
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["jobs"][0]["operator_registration_number"] == "123456"
    assert uploaded.json()["jobs"][0]["operator_name"] == "Saude Exemplo"
    deleted = client.delete(
        f"/api/validations/{uploaded.json()['jobs'][0]['id']}",
        headers=admin_headers,
    )
    assert deleted.status_code == 200, deleted.text


def test_delete_validation_removes_xml_and_results_and_recalculates_batch(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
):
    uploaded = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[
            ("files", ("one.xml", SAMPLE_XML, "application/xml")),
            ("files", ("two.xml", SAMPLE_XML, "application/xml")),
        ],
    )
    assert uploaded.status_code == 201, uploaded.text
    body = uploaded.json()
    batch_id = body["batch_id"]
    job_ids = [job["id"] for job in body["jobs"]]
    db_session.add_all(
        [
            ValidationGuideSummary(
                job_id=job_id,
                guide_number=f"GUIA-{index}",
                guide_type="Guia SP/SADT",
            )
            for index, job_id in enumerate(job_ids, start=1)
        ]
    )
    db_session.add_all(
        [
            ValidationFinding(
                job_id=job_id,
                code="TEST-001",
                category="ESTRUTURAL",
                severity="ALERTA",
                rule_violated="Regra de teste",
                description="Achado usado para verificar exclusão em cascata.",
                explanation="Registro temporário do teste.",
                suggested_fix="Nenhuma ação.",
                normative_reference="Teste",
            )
            for job_id in job_ids
        ]
    )
    db_session.commit()
    assert (
        db_session.query(ValidationGuideSummary)
        .filter(ValidationGuideSummary.job_id.in_(job_ids))
        .count()
        == 2
    )
    assert db_session.query(ValidationFinding).filter(ValidationFinding.job_id.in_(job_ids)).count() > 0
    original_paths = {
        job.id: Path(job.encrypted_file_path)
        for job in db_session.query(ValidationJob).filter(ValidationJob.id.in_(job_ids)).all()
    }
    assert all(path.exists() for path in original_paths.values())

    first_delete = client.delete(f"/api/validations/{job_ids[0]}", headers=admin_headers)
    assert first_delete.status_code == 200, first_delete.text
    assert first_delete.json() == {"deleted": True}
    assert not original_paths[job_ids[0]].exists()
    remaining_batch = db_session.get(ValidationBatch, batch_id)
    assert remaining_batch is not None
    assert remaining_batch.total_files == 1
    assert (
        remaining_batch.approved_count
        + remaining_batch.warning_count
        + remaining_batch.rejected_count
    ) == 1

    second_delete = client.delete(f"/api/validations/{job_ids[1]}", headers=admin_headers)
    assert second_delete.status_code == 200, second_delete.text
    assert not original_paths[job_ids[1]].exists()
    assert db_session.get(ValidationBatch, batch_id) is None
    assert db_session.query(ValidationJob).filter(ValidationJob.id.in_(job_ids)).count() == 0
    assert db_session.query(ValidationGuideSummary).filter(ValidationGuideSummary.job_id.in_(job_ids)).count() == 0
    assert db_session.query(ValidationFinding).filter(ValidationFinding.job_id.in_(job_ids)).count() == 0
    assert (
        db_session.query(AuditLog)
        .filter(
            AuditLog.action == "XML_VALIDATION_DELETED",
            AuditLog.resource_id.in_(job_ids),
        )
        .count()
        == 2
    )
