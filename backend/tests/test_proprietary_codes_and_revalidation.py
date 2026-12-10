from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import TussTableMetadata, TussTerm
from app.modules.validator_engine.orchestrator import register_validator_step
from app.modules.validator_engine.tuss_validator import validate_tuss_terms

XML_WITH_PROPRIETARY_AND_CONTRACT_CODE = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:identificacaoTransacao>
      <ans:tipoTransacao>ENVIO_LOTE_GUIAS</ans:tipoTransacao>
      <ans:sequencialTransacao>100</ans:sequencialTransacao>
      <ans:dataRegistroTransacao>2026-10-10</ans:dataRegistroTransacao>
      <ans:horaRegistroTransacao>10:00:00</ans:horaRegistroTransacao>
    </ans:identificacaoTransacao>
    <ans:origem>
      <ans:identificacaoPrestador>
        <ans:CNPJ>12345678000195</ans:CNPJ>
      </ans:identificacaoPrestador>
    </ans:origem>
    <ans:destino>
      <ans:registroANS>359017</ans:registroANS>
    </ans:destino>
    <ans:Padrao>4.03.00</ans:Padrao>
  </ans:cabecalho>
  <ans:prestadorParaOperadora>
    <ans:loteGuias>
      <ans:numeroLote>9001</ans:numeroLote>
      <ans:guiasTISS>
        <ans:guiaSP-SADT>
          <ans:cabecalhoGuia>
            <ans:registroANS>359017</ans:registroANS>
            <ans:numeroGuiaPrestador>GUIA-PROP-01</ans:numeroGuiaPrestador>
          </ans:cabecalhoGuia>
          <ans:procedimentosExecutados>
            <ans:procedimentoExecutado>
              <ans:dataExecucao>2026-10-10</ans:dataExecucao>
              <ans:procedimento>
                <ans:codigoTabela>00</ans:codigoTabela>
                <ans:codigoProcedimento>PACOTE999</ans:codigoProcedimento>
                <ans:descricaoProcedimento>Pacote Contratual Operadora</ans:descricaoProcedimento>
              </ans:procedimento>
            </ans:procedimentoExecutado>
            <ans:procedimentoExecutado>
              <ans:dataExecucao>2026-10-10</ans:dataExecucao>
              <ans:procedimento>
                <ans:codigoTabela>22</ans:codigoTabela>
                <ans:codigoProcedimento>00010014</ans:codigoProcedimento>
                <ans:descricaoProcedimento>Consulta Contratual AMB</ans:descricaoProcedimento>
              </ans:procedimento>
            </ans:procedimentoExecutado>
          </ans:procedimentosExecutados>
          <ans:valorTotal>
            <ans:valorProcedimentos>300.00</ans:valorProcedimentos>
            <ans:valorTotalGeral>300.00</ans:valorTotalGeral>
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


def _seed_tuss_22(db: Session) -> None:
    db.add(
        TussTableMetadata(
            table_code="22",
            table_name="Procedimentos e eventos em saúde",
            category="PROCEDIMENTOS",
            version_competence="2026-11",
            official_source_url="https://www.gov.br/ans",
            sha256_hash="a" * 64,
            records_count=1,
            is_active=True,
        )
    )
    db.add(
        TussTerm(
            table_code="22",
            term_code="10101012",
            description="Consulta em consultório",
            category="PROCEDIMENTOS",
            start_validity=date(2010, 1, 1),
            end_validity=None,
            competence_version="2026-11",
            official_source="https://www.gov.br/ans",
        )
    )
    db.commit()


def test_proprietary_table_00_does_not_fail_and_custom_exception_resolves_on_revalidate(
    client: TestClient,
    admin_headers: dict[str, str],
    db_session: Session,
):
    register_validator_step(validate_tuss_terms)
    _seed_tuss_22(db_session)

    # 1. Upload XML before registering custom exception 00010014
    up = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("lote_proprio.xml", XML_WITH_PROPRIETARY_AND_CONTRACT_CODE, "application/xml"))],
    )
    assert up.status_code == 201, up.text
    job_id = up.json()["jobs"][0]["id"]

    detail1 = client.get(f"/api/validations/{job_id}", headers=admin_headers).json()
    codes1 = [f["code"] for f in detail1["findings"]]
    # Table 00 must NEVER emit TUSS-CATALOG-002; instead emits INFORMACAO TUSS-PROP-001
    assert "TUSS-CATALOG-002" not in codes1
    assert "TUSS-PROP-001" in codes1
    # Unknown code 00010014 on table 22 emits ALERTA TUSS-001
    assert "TUSS-001" in codes1

    # 2. Register 00010014 as contractual exception for operator 359017 via CSV bulk import
    csv_payload = (
        "registro_ans;tabela;codigo;descricao;inicio_vigencia\n"
        "359017;22;00010014;Consulta Contratual AMB;2020-01-01\n"
        "359017;00;PACOTE999;Pacote Contratual Operadora;2020-01-01\n"
    ).encode("utf-8")
    imp = client.post(
        "/api/catalog/custom-codes/import",
        headers=admin_headers,
        files=[("file", ("excecoes_operadora.csv", csv_payload, "text/csv"))],
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["imported"] == 2

    # 3. Revalidate existing job without re-uploading
    reval = client.post(f"/api/validations/{job_id}/revalidate", headers=admin_headers)
    assert reval.status_code == 200, reval.text
    detail2 = reval.json()
    codes2 = [f["code"] for f in detail2["findings"]]
    assert "TUSS-001" not in codes2
    assert "TUSS-PROP-MATCH" in codes2
