from __future__ import annotations

import io
import zipfile
from decimal import Decimal

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.db.models import ValidationGuideSummary
from app.modules.reports.router import _safe_csv_text

REPORT_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:identificacaoTransacao>
      <ans:tipoTransacao>ENVIO_LOTE_GUIAS</ans:tipoTransacao>
    </ans:identificacaoTransacao>
    <ans:Padrao>4.03.00</ans:Padrao>
  </ans:cabecalho>
  <ans:prestadorParaOperadora>
    <ans:loteGuias><ans:numeroLote>123</ans:numeroLote></ans:loteGuias>
  </ans:prestadorParaOperadora>
</ans:mensagemTISS>
"""


def test_report_downloads_pdf_xlsx_and_csv(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
):
    upload = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("relatorio.xml", REPORT_XML, "application/xml"))],
    )
    assert upload.status_code == 201
    job_id = upload.json()["jobs"][0]["id"]
    db_session.add(
        ValidationGuideSummary(
            job_id=job_id,
            guide_number="GUIA-001",
            guide_type="Guia SP/SADT",
            informed_total_value=Decimal("125.40"),
            calculated_total_value=Decimal("125.40"),
        )
    )
    db_session.commit()

    pdf = client.get(f"/api/reports/job/{job_id}?format=pdf", headers=admin_headers)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"].startswith("application/pdf")
    assert pdf.content.startswith(b"%PDF-")

    xlsx = client.get(f"/api/reports/job/{job_id}?format=xlsx", headers=admin_headers)
    assert xlsx.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(xlsx.content))
    workbook = load_workbook(io.BytesIO(xlsx.content), read_only=True)
    assert workbook.sheetnames == ["Resumo", "Inconsistências", "Guias"]
    assert workbook["Resumo"]["B2"].value == "relatorio.xml"
    assert workbook["Guias"]["A2"].value == "GUIA-001"
    assert workbook["Guias"]["G2"].value == "125.40"
    workbook.close()

    csv = client.get(f"/api/reports/job/{job_id}?format=csv", headers=admin_headers)
    assert csv.status_code == 200
    assert csv.content.startswith(b"\xef\xbb\xbf")
    csv_text = csv.content.decode("utf-8-sig")
    assert "relatorio.xml" in csv_text
    assert "GUIA-001" in csv_text


def test_report_rejects_unknown_format_and_hides_other_users_jobs(
    client: TestClient,
    admin_headers: dict[str, str],
):
    upload = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("relatorio.xml", REPORT_XML, "application/xml"))],
    )
    job_id = upload.json()["jobs"][0]["id"]

    invalid_format = client.get(
        f"/api/reports/job/{job_id}?format=html",
        headers=admin_headers,
    )
    assert invalid_format.status_code == 422

    created = client.post(
        "/api/auth/users",
        headers=admin_headers,
        json={
            "email": "report-reader@hospital.local",
            "full_name": "Leitor de Relatórios",
            "password": "Leitor@2026!Hospital",
            "role": "LEITOR",
        },
    )
    assert created.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={
            "email": "report-reader@hospital.local",
            "password": "Leitor@2026!Hospital",
        },
    )
    reader_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    denied = client.get(f"/api/reports/job/{job_id}?format=csv", headers=reader_headers)
    assert denied.status_code == 403


def test_csv_text_escapes_spreadsheet_formulas():
    assert _safe_csv_text("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert _safe_csv_text("texto comum") == "texto comum"
