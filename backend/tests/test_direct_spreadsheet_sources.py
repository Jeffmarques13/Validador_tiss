from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy.orm import Session

from app.db.models import TussTableMetadata
from app.modules.validator_engine.orchestrator import register_validator_step
from app.modules.validator_engine.tuss_validator import validate_tuss_terms

XML_OPERATOR_DIRECT = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:identificacaoTransacao>
      <ans:tipoTransacao>ENVIO_LOTE_GUIAS</ans:tipoTransacao>
      <ans:sequencialTransacao>301</ans:sequencialTransacao>
      <ans:dataRegistroTransacao>2026-10-15</ans:dataRegistroTransacao>
      <ans:horaRegistroTransacao>10:00:00</ans:horaRegistroTransacao>
    </ans:identificacaoTransacao>
    <ans:origem>
      <ans:identificacaoPrestador>
        <ans:CNPJ>11222333000181</ans:CNPJ>
      </ans:identificacaoPrestador>
    </ans:origem>
    <ans:destino>
      <ans:registroANS>326305</ans:registroANS>
    </ans:destino>
    <ans:Padrao>4.03.00</ans:Padrao>
  </ans:cabecalho>
  <ans:prestadorParaOperadora>
    <ans:loteGuias>
      <ans:numeroLote>505</ans:numeroLote>
      <ans:guiasTISS>
        <ans:guiaSP-SADT>
          <ans:cabecalhoGuia>
            <ans:registroANS>326305</ans:registroANS>
            <ans:numeroGuiaPrestador>GUIA-DIR-01</ans:numeroGuiaPrestador>
          </ans:cabecalhoGuia>
          <ans:procedimentosExecutados>
            <ans:procedimentoExecutado>
              <ans:dataExecucao>2026-10-14</ans:dataExecucao>
              <ans:procedimento>
                <ans:codigoTabela>22</ans:codigoTabela>
                <ans:codigoProcedimento>00010014</ans:codigoProcedimento>
              </ans:procedimento>
            </ans:procedimentoExecutado>
          </ans:procedimentosExecutados>
          <ans:valorTotal>
            <ans:valorProcedimentos>150.00</ans:valorProcedimentos>
            <ans:valorTotalGeral>150.00</ans:valorTotalGeral>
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


def test_direct_folder_excel_auto_layout_detection_and_ondemand_validation(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
    tmp_path: Path,
):
    register_validator_step(validate_tuss_terms)
    db_session.add(
        TussTableMetadata(
            table_code="22",
            table_name="Procedimentos e eventos em saúde",
            category="PROCEDIMENTOS",
            version_competence="2026-11",
            official_source_url="https://www.gov.br/ans",
            sha256_hash="b" * 64,
            records_count=0,
            is_active=True,
        )
    )
    db_session.commit()

    # Build a messy operator Excel inside a folder (title rows 1..4, non-standard header on row 5!)
    op_folder = tmp_path / "tabelas_operadora_326305"
    op_folder.mkdir()
    excel_path = op_folder / "Tabela_Especial_Operadora.xlsx"

    wb = Workbook()
    ws = wb.active
    ws.title = "Procedimentos Contratuais"
    ws.append(["OPERADORA EXEMPLO SAÚDE — TABELA CONTRATUAL 2026"])
    ws.append(["Competência: Outubro/2026"])
    ws.append([])
    ws.append([])
    ws.append(["CD_PRO_FAT", "NOMENCLATURA DO ITEM", "VALOR CONTRATO", "DT_INICIO"])
    ws.append(["00010014", "Consulta Especial Contratual", 150.0, date(2020, 1, 1)])
    ws.append(["206199", "Material Especial Hospitalar", 42.5, date(2020, 1, 1)])
    wb.save(excel_path)
    wb.close()

    # 0. Browse directory visually via /sources/browse
    browse = client.get(
        "/api/catalog/custom-codes/sources/browse",
        headers=admin_headers,
        params={"path": str(tmp_path)},
    )
    assert browse.status_code == 200, browse.text
    bjson = browse.json()
    assert any(d["name"] == "tabelas_operadora_326305" for d in bjson["directories"])

    browse_inner = client.get(
        "/api/catalog/custom-codes/sources/browse",
        headers=admin_headers,
        params={"path": str(op_folder)},
    )
    assert browse_inner.status_code == 200
    assert any(f["name"] == "Tabela_Especial_Operadora.xlsx" for f in browse_inner.json()["files"])

    # 1. Inspect folder & auto-detect layout
    insp = client.post(
        "/api/catalog/custom-codes/sources/inspect",
        headers=admin_headers,
        json={"path": str(op_folder)},
    )
    assert insp.status_code == 200, insp.text
    info = insp.json()
    assert info["source_kind"] == "FOLDER"
    assert info["detected_header_row"] == 5
    assert info["detected_code_column"] == "CD_PRO_FAT"
    assert info["detected_description_column"] == "NOMENCLATURA DO ITEM"
    assert len(info["sample_rows"]) == 2

    # 2. Save direct folder source pointer (zero DB import!)
    created = client.post(
        "/api/catalog/custom-codes/sources",
        headers=admin_headers,
        json={
            "name": "Pasta Tabelas Operadora 326305",
            "operator_ans_code": "326305",
            "default_table_code": "*",
            "path": str(op_folder),
            "header_row_index": info["detected_header_row"],
            "code_column": info["detected_code_column"],
            "description_column": info["detected_description_column"],
            "start_date_column": info["detected_start_date_column"],
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["path_available"] is True
    assert created.json()["files_count"] == 1

    # 3. Validate XML -> reads directly from Excel in folder and validates 00010014 without TUSS-001!
    up = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("lote_direto.xml", XML_OPERATOR_DIRECT, "application/xml"))],
    )
    assert up.status_code == 201, up.text
    job_id = up.json()["jobs"][0]["id"]
    detail = client.get(f"/api/validations/{job_id}", headers=admin_headers).json()
    codes = [f["code"] for f in detail["findings"]]
    assert "TUSS-001" not in codes
    assert "TUSS-PROP-MATCH" in codes
    assert any("Tabela_Especial_Operadora.xlsx" in f["description"] for f in detail["findings"])


def test_direct_pdf_table_auto_detection_and_ondemand_validation(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
    tmp_path: Path,
):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

    register_validator_step(validate_tuss_terms)
    db_session.add(
        TussTableMetadata(
            table_code="22",
            table_name="Procedimentos e eventos em saúde",
            category="PROCEDIMENTOS",
            version_competence="2026-11",
            official_source_url="https://www.gov.br/ans",
            sha256_hash="c" * 64,
            records_count=0,
            is_active=True,
        )
    )
    db_session.commit()

    pdf_path = tmp_path / "Tabela_Operadora_326305.pdf"
    doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
    tbl = Table(
        [
            ["CODIGO", "DESCRICAO", "VALOR"],
            ["00010014", "Consulta Contratual PDF", "150,00"],
            ["206199", "Material Contratual PDF", "42,50"],
        ]
    )
    tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    doc.build([tbl])

    # Browse shows PDF
    browse = client.get(
        "/api/catalog/custom-codes/sources/browse",
        headers=admin_headers,
        params={"path": str(tmp_path)},
    )
    assert browse.status_code == 200
    assert any(f["name"] == "Tabela_Operadora_326305.pdf" for f in browse.json()["files"])

    # Inspect PDF auto-detects columns
    insp = client.post(
        "/api/catalog/custom-codes/sources/inspect",
        headers=admin_headers,
        json={"path": str(pdf_path)},
    )
    assert insp.status_code == 200, insp.text
    info = insp.json()
    assert info["detected_code_column"] == "CODIGO"
    assert info["detected_description_column"] == "DESCRICAO"

    # Save direct PDF source
    created = client.post(
        "/api/catalog/custom-codes/sources",
        headers=admin_headers,
        json={
            "name": "Tabela PDF 326305",
            "operator_ans_code": "326305",
            "default_table_code": "*",
            "path": str(pdf_path),
            "code_column": info["detected_code_column"],
            "description_column": info["detected_description_column"],
        },
    )
    assert created.status_code == 201, created.text

    # Validate XML directly against PDF!
    up = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("lote_pdf.xml", XML_OPERATOR_DIRECT, "application/xml"))],
    )
    assert up.status_code == 201
    job_id = up.json()["jobs"][0]["id"]
    detail = client.get(f"/api/validations/{job_id}", headers=admin_headers).json()
    codes = [f["code"] for f in detail["findings"]]
    assert "TUSS-001" not in codes
    assert "TUSS-PROP-MATCH" in codes
    assert any("Tabela_Operadora_326305.pdf" in f["description"] for f in detail["findings"])
