from __future__ import annotations

import io
import zipfile
from pathlib import Path
from fastapi.testclient import TestClient

from app.db.models import TissComponentVersion

SAMPLE_SADT_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:identificacaoTransacao>
      <ans:tipoTransacao>ENVIO_LOTE_GUIAS</ans:tipoTransacao>
      <ans:sequencialTransacao>1001</ans:sequencialTransacao>
      <ans:dataRegistroTransacao>2026-10-15</ans:dataRegistroTransacao>
      <ans:horaRegistroTransacao>09:30:00</ans:horaRegistroTransacao>
    </ans:identificacaoTransacao>
    <ans:origem>
      <ans:identificacaoPrestador>
        <ans:CNPJ>12345678000195</ans:CNPJ>
      </ans:identificacaoPrestador>
    </ans:origem>
    <ans:destino>
      <ans:registroANS>123456</ans:registroANS>
    </ans:destino>
    <ans:Padrao>4.03.00</ans:Padrao>
  </ans:cabecalho>
  <ans:prestadorParaOperadora>
    <ans:loteGuias>
      <ans:numeroLote>20261001</ans:numeroLote>
      <ans:guiasTISS>
        <ans:guiaSP-SADT>
          <ans:cabecalhoGuia>
            <ans:registroANS>123456</ans:registroANS>
            <ans:numeroGuiaPrestador>GUIA-001</ans:numeroGuiaPrestador>
          </ans:cabecalhoGuia>
          <ans:valorTotal>
            <ans:valorProcedimentos>250.00</ans:valorProcedimentos>
            <ans:valorTotalGeral>250.00</ans:valorTotalGeral>
          </ans:valorTotal>
        </ans:guiaSP-SADT>
      </ans:guiasTISS>
    </ans:loteGuias>
  </ans:prestadorParaOperadora>
  <ans:epilogo>
    <ans:hash>00000000000000000000000000000000</ans:hash>
  </ans:epilogo>
</ans:mensagemTISS>
"""


def test_upload_xml_extracts_metadata_and_preserves_exact_original_bytes(
    client: TestClient, admin_headers: dict[str, str]
):
    res = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("lote_sadt_001.xml", SAMPLE_SADT_XML, "application/xml"))],
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["total_files"] == 1
    job = body["jobs"][0]
    assert job["original_filename"] == "lote_sadt_001.xml"
    assert job["detected_tiss_version"] == "4.03.00"
    assert job["message_type"] == "Lote de Guias"
    assert job["guide_type"] == "Guia SP/SADT"
    assert job["lot_number"] == "20261001"
    assert job["guides_count"] == 1
    assert job["informed_total_value"] == "250.00"

    # View XML text endpoint
    xml_view = client.get(f"/api/validations/{job['id']}/xml", headers=admin_headers)
    assert xml_view.status_code == 200
    assert "<ans:numeroLote>20261001</ans:numeroLote>" in xml_view.json()["xml_text"]

    # Download unmodified original bytes
    dl = client.get(f"/api/validations/{job['id']}/download-original", headers=admin_headers)
    assert dl.status_code == 200
    assert dl.content == SAMPLE_SADT_XML


def test_zip_multi_xml_import_and_zipslip_rejection(
    client: TestClient, admin_headers: dict[str, str]
):
    # Valid ZIP containing 2 XMLs
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("lote_a.xml", SAMPLE_SADT_XML)
        zf.writestr("subpasta/lote_b.xml", SAMPLE_SADT_XML)
    res = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("pacote_lotes.zip", buf.getvalue(), "application/zip"))],
    )
    assert res.status_code == 201
    assert res.json()["total_files"] == 2

    # Malicious ZipSlip traversal
    evil_buf = io.BytesIO()
    with zipfile.ZipFile(evil_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("../../etc/evil.xml", SAMPLE_SADT_XML)
    evil_res = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("evil.zip", evil_buf.getvalue(), "application/zip"))],
    )
    assert evil_res.status_code == 400
    assert "SEC-ZIP-005" in evil_res.json()["detail"]


def test_xxe_billion_laughs_and_disguised_exe_blocked(
    client: TestClient, admin_headers: dict[str, str]
):
    xxe_payload = b"""<?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///c:/windows/win.ini"> ]>
    <ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">&xxe;</ans:mensagemTISS>
    """
    res_xxe = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("attack_xxe.xml", xxe_payload, "application/xml"))],
    )
    assert res_xxe.status_code == 201
    job_id = res_xxe.json()["jobs"][0]["id"]
    detail = client.get(f"/api/validations/{job_id}", headers=admin_headers).json()
    assert detail["status"] == "REPROVADO"
    assert any("SEC-XXE" in f["code"] for f in detail["findings"])

    billion_laughs = b"""<?xml version="1.0"?>
    <!DOCTYPE lolz [
      <!ENTITY lol "lol">
      <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
    ]>
    <lolz>&lol2;</lolz>
    """
    res_bl = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("billion_laughs.xml", billion_laughs, "application/xml"))],
    )
    assert res_bl.status_code == 201
    bl_id = res_bl.json()["jobs"][0]["id"]
    bl_detail = client.get(f"/api/validations/{bl_id}", headers=admin_headers).json()
    assert bl_detail["status"] == "REPROVADO"
    assert any("SEC-DOS" in f["code"] or "SEC-XXE" in f["code"] for f in bl_detail["findings"])

    disguised_exe = b"MZ\x90\x00\x03\x00\x00\x00fake_pe_executable_payload"
    res_exe = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("falso_xml.xml", disguised_exe, "application/xml"))],
    )
    assert res_exe.status_code == 201
    exe_id = res_exe.json()["jobs"][0]["id"]
    exe_detail = client.get(f"/api/validations/{exe_id}", headers=admin_headers).json()
    assert exe_detail["status"] == "REPROVADO"
    assert any(f["code"] == "SEC-FILE-001" for f in exe_detail["findings"])


def test_active_xsd_catalog_validates_uploaded_xml(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session,
    tmp_path: Path,
):
    schema_dir = tmp_path / "xsd"
    schema_dir.mkdir()
    root_xsd = schema_dir / "tissV4_03_00.xsd"
    root_xsd.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas"
           targetNamespace="http://www.ans.gov.br/padroes/tiss/schemas"
           elementFormDefault="qualified">
  <xs:element name="mensagemTISS">
    <xs:complexType>
      <xs:sequence>
        <xs:element name="cabecalho">
          <xs:complexType>
            <xs:sequence>
              <xs:element name="Padrao" type="xs:string"/>
              <xs:element name="origem" type="xs:string"/>
            </xs:sequence>
          </xs:complexType>
        </xs:element>
      </xs:sequence>
    </xs:complexType>
  </xs:element>
</xs:schema>
""",
        encoding="utf-8",
    )
    db_session.add(
        TissComponentVersion(
            component="COMUNICACAO",
            version_code="04.03.00",
            competence="2026-10",
            root_xsd_filename=root_xsd.name,
            schema_directory=str(schema_dir),
            official_source_url="https://www.gov.br/ans/teste",
            status="ACTIVE",
        )
    )
    db_session.commit()

    valid_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:Padrao>4.03.00</ans:Padrao>
    <ans:origem>prestador</ans:origem>
  </ans:cabecalho>
</ans:mensagemTISS>
"""
    res = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("lote_xsd_valido.xml", valid_xml, "application/xml"))],
    )
    assert res.status_code == 201
    job = res.json()["jobs"][0]
    assert job["schema_version_used"] == "04.03.00"

    invalid_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:Padrao>4.03.00</ans:Padrao>
  </ans:cabecalho>
</ans:mensagemTISS>
"""
    res_invalid = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("lote_xsd_invalido.xml", invalid_xml, "application/xml"))],
    )
    assert res_invalid.status_code == 201
    invalid_detail = client.get(
        f"/api/validations/{res_invalid.json()['jobs'][0]['id']}",
        headers=admin_headers,
    ).json()
    assert invalid_detail["status"] == "REPROVADO"
    assert any(f["code"] == "XSD-001" for f in invalid_detail["findings"])
