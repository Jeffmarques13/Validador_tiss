from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import TussTableMetadata, TussTerm
from app.modules.validator_engine.orchestrator import register_validator_step
from app.modules.validator_engine.tuss_validator import validate_tuss_terms

XML_DESC_AND_CODE_DIVERGENCE = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:identificacaoTransacao>
      <ans:tipoTransacao>ENVIO_LOTE_GUIAS</ans:tipoTransacao>
      <ans:sequencialTransacao>888</ans:sequencialTransacao>
      <ans:dataRegistroTransacao>2026-10-15</ans:dataRegistroTransacao>
      <ans:horaRegistroTransacao>11:00:00</ans:horaRegistroTransacao>
    </ans:identificacaoTransacao>
    <ans:origem>
      <ans:identificacaoPrestador>
        <ans:CNPJ>11222333000181</ans:CNPJ>
      </ans:identificacaoPrestador>
    </ans:origem>
    <ans:destino>
      <ans:registroANS>359017</ans:registroANS>
    </ans:destino>
    <ans:Padrao>4.03.00</ans:Padrao>
  </ans:cabecalho>
  <ans:prestadorParaOperadora>
    <ans:loteGuias>
      <ans:numeroLote>888</ans:numeroLote>
      <ans:guiasTISS>
        <ans:guiaSP-SADT>
          <ans:cabecalhoGuia>
            <ans:registroANS>359017</ans:registroANS>
            <ans:numeroGuiaPrestador>GUIA-DIV-01</ans:numeroGuiaPrestador>
          </ans:cabecalhoGuia>
          <ans:procedimentosExecutados>
            <ans:procedimentoExecutado>
              <ans:dataExecucao>2026-10-14</ans:dataExecucao>
              <ans:procedimento>
                <ans:codigoTabela>22</ans:codigoTabela>
                <ans:codigoProcedimento>10101012</ans:codigoProcedimento>
                <ans:descricaoProcedimento>RESSONANCIA MAGNETICA DE CRANIO</ans:descricaoProcedimento>
              </ans:procedimento>
            </ans:procedimentoExecutado>
            <ans:procedimentoExecutado>
              <ans:dataExecucao>2026-10-14</ans:dataExecucao>
              <ans:procedimento>
                <ans:codigoTabela>22</ans:codigoTabela>
                <ans:codigoProcedimento>99999999</ans:codigoProcedimento>
                <ans:descricaoProcedimento>HEMOGRAMA COMPLETO SANGUE TOTAL</ans:descricaoProcedimento>
              </ans:procedimento>
            </ans:procedimentoExecutado>
          </ans:procedimentosExecutados>
          <ans:valorTotal>
            <ans:valorProcedimentos>200.00</ans:valorProcedimentos>
            <ans:valorTotalGeral>200.00</ans:valorTotalGeral>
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


def test_code_description_divergence_accept_corrected_xml_and_erp_email_workflow(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
):
    register_validator_step(validate_tuss_terms)
    db_session.add(
        TussTableMetadata(
            table_code="22",
            table_name="Procedimentos e eventos em saúde",
            category="PROCEDIMENTOS",
            version_competence="2026-11",
            official_source_url="https://www.gov.br/ans",
            sha256_hash="d" * 64,
            records_count=2,
            is_active=True,
        )
    )
    db_session.add_all(
        [
            TussTerm(
                table_code="22",
                term_code="10101012",
                description="Consulta em consultório (no horário normal ou preestabelecido)",
                category="PROCEDIMENTOS",
                start_validity=date(2010, 1, 1),
                end_validity=None,
                competence_version="2026-11",
                official_source="https://www.gov.br/ans",
            ),
            TussTerm(
                table_code="22",
                term_code="40304361",
                description="Hemograma com contagem de plaquetas ou frações (eritrograma, leucograma, plaquetas)",
                category="PROCEDIMENTOS",
                start_validity=date(2010, 1, 1),
                end_validity=None,
                competence_version="2026-11",
                official_source="https://www.gov.br/ans",
            ),
        ]
    )
    db_session.commit()

    # 1. Upload XML -> should detect DESCRIPTION_MISMATCH + CODE_NOT_FOUND with suggestion 40304361
    up = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("lote_divergencias.xml", XML_DESC_AND_CODE_DIVERGENCE, "application/xml"))],
    )
    assert up.status_code == 201, up.text
    job_id = up.json()["jobs"][0]["id"]

    adj_res = client.get(f"/api/adjustments/job/{job_id}", headers=admin_headers)
    assert adj_res.status_code == 200
    adjustments = adj_res.json()
    assert len(adjustments) == 2

    by_type = {a["divergence_type"]: a for a in adjustments}
    assert "DESCRIPTION_MISMATCH" in by_type
    assert "CODE_NOT_FOUND" in by_type
    assert by_type["CODE_NOT_FOUND"]["suggested_code"] == "40304361"

    # 2. Accept CODE_NOT_FOUND fix and reject DESCRIPTION_MISMATCH
    apply_res = client.post(
        f"/api/adjustments/job/{job_id}/apply",
        headers=admin_headers,
        json={
            "decisions": [
                {
                    "id": by_type["CODE_NOT_FOUND"]["id"],
                    "decision": "ACCEPTED",
                    "final_code": "40304361",
                    "final_description": by_type["CODE_NOT_FOUND"]["suggested_description"],
                    "justification": "Corrigir de-para no ERP para código TUSS oficial",
                },
                {
                    "id": by_type["DESCRIPTION_MISMATCH"]["id"],
                    "decision": "REJECTED",
                },
            ]
        },
    )
    assert apply_res.status_code == 200, apply_res.text
    assert apply_res.json()["accepted_count"] == 1
    assert apply_res.json()["corrected_xml_copy_generated"] is True

    # 3. Verify original XML untouched while separate corrected copy has 40304361
    orig = client.get(f"/api/validations/{job_id}/download-original", headers=admin_headers)
    assert orig.content == XML_DESC_AND_CODE_DIVERGENCE
    corr = client.get(
        f"/api/validations/{job_id}/download-original?suggested=true", headers=admin_headers
    )
    assert corr.status_code == 200
    assert b"40304361" in corr.content
    assert b"99999999" not in corr.content

    # 4. Verify consolidated ERP queue, Excel export, and Email Draft
    queue = client.get("/api/adjustments/queue", headers=admin_headers)
    assert queue.status_code == 200
    assert len(queue.json()) == 1

    xlsx = client.post(
        "/api/adjustments/export-excel",
        headers=admin_headers,
        json={"job_id": job_id},
    )
    assert xlsx.status_code == 200
    assert xlsx.content.startswith(b"PK")

    draft = client.post(
        "/api/adjustments/email-draft",
        headers=admin_headers,
        json={
            "job_id": job_id,
            "recipients": "ti@hospital.local",
            "mark_as_sent": True,
        },
    )
    assert draft.status_code == 200
    assert "40304361" in draft.json()["body"]
    assert "99999999" in draft.json()["body"]

    # After marking as sent, unsent queue is empty
    queue_after = client.get("/api/adjustments/queue?only_unsent=true", headers=admin_headers)
    assert queue_after.json() == []
