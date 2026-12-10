from __future__ import annotations

from fastapi.testclient import TestClient

from app.modules.validator_engine.business_rules import (
    compute_tiss_epilogue_md5,
    is_valid_cnpj,
    is_valid_cns,
    is_valid_cpf,
    validate_complementary_business_rules,
)
from app.modules.validator_engine.calc_validator import validate_financial_calculations
from app.modules.validator_engine.orchestrator import register_validator_step

XML_FINANCIAL_AND_BIZ_ISSUES = b"""<?xml version="1.0" encoding="UTF-8"?>
<ans:mensagemTISS xmlns:ans="http://www.ans.gov.br/padroes/tiss/schemas">
  <ans:cabecalho>
    <ans:identificacaoTransacao>
      <ans:tipoTransacao>ENVIO_LOTE_GUIAS</ans:tipoTransacao>
      <ans:sequencialTransacao>200</ans:sequencialTransacao>
      <ans:dataRegistroTransacao>2026-10-10</ans:dataRegistroTransacao>
      <ans:horaRegistroTransacao>10:00:00</ans:horaRegistroTransacao>
    </ans:identificacaoTransacao>
    <ans:origem>
      <ans:identificacaoPrestador>
        <ans:CNPJ>11111111111111</ans:CNPJ>
      </ans:identificacaoPrestador>
    </ans:origem>
    <ans:destino>
      <ans:registroANS>359017</ans:registroANS>
    </ans:destino>
    <ans:Padrao>4.03.00</ans:Padrao>
  </ans:cabecalho>
  <ans:prestadorParaOperadora>
    <ans:loteGuias>
      <ans:numeroLote>777</ans:numeroLote>
      <ans:guiasTISS>
        <ans:guiaSP-SADT>
          <ans:cabecalhoGuia>
            <ans:registroANS>359017</ans:registroANS>
            <ans:numeroGuiaPrestador>G-100</ans:numeroGuiaPrestador>
          </ans:cabecalhoGuia>
          <ans:procedimentosExecutados>
            <ans:procedimentoExecutado>
              <ans:sequencialItem>1</ans:sequencialItem>
              <ans:dataExecucao>2026-10-09</ans:dataExecucao>
              <ans:quantidadeExecutada>2</ans:quantidadeExecutada>
              <ans:reducaoAcrescimo>1.00</ans:reducaoAcrescimo>
              <ans:valorUnitario>50.00</ans:valorUnitario>
              <ans:valorTotal>120.00</ans:valorTotal>
            </ans:procedimentoExecutado>
            <ans:procedimentoExecutado>
              <ans:sequencialItem>1</ans:sequencialItem>
              <ans:dataExecucao>2026-10-09</ans:dataExecucao>
              <ans:quantidadeExecutada>0</ans:quantidadeExecutada>
              <ans:valorUnitario>10.00</ans:valorUnitario>
              <ans:valorTotal>-5.00</ans:valorTotal>
            </ans:procedimentoExecutado>
          </ans:procedimentosExecutados>
          <ans:valorTotal>
            <ans:valorProcedimentos>999.00</ans:valorProcedimentos>
            <ans:valorTotalGeral>999.00</ans:valorTotalGeral>
          </ans:valorTotal>
        </ans:guiaSP-SADT>
        <ans:guiaResumoInternacao>
          <ans:cabecalhoGuia>
            <ans:registroANS>359017</ans:registroANS>
            <ans:numeroGuiaPrestador>G-100</ans:numeroGuiaPrestador>
          </ans:cabecalhoGuia>
          <ans:dadosInternacao>
            <ans:dataInicioFaturamento>2026-10-15</ans:dataInicioFaturamento>
            <ans:dataFinalFaturamento>2026-10-10</ans:dataFinalFaturamento>
          </ans:dadosInternacao>
          <ans:valorTotal>
            <ans:valorTotalGeral>0.00</ans:valorTotalGeral>
          </ans:valorTotal>
        </ans:guiaResumoInternacao>
      </ans:guiasTISS>
    </ans:loteGuias>
  </ans:prestadorParaOperadora>
  <ans:epilogo>
    <ans:hash>aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa</ans:hash>
  </ans:epilogo>
</ans:mensagemTISS>
"""


def test_cpf_cnpj_cns_check_digit_algorithms():
    assert is_valid_cpf("52998224725") is True
    assert is_valid_cpf("11111111111") is False
    assert is_valid_cnpj("11222333000181") is True
    assert is_valid_cnpj("11111111111111") is False
    assert is_valid_cns("700000000000000") is False
    assert is_valid_cns("898001160660761") is True


def test_financial_decimal_and_business_rules_with_suggested_copy(
    client: TestClient,
    admin_headers: dict[str, str],
):
    register_validator_step(validate_financial_calculations)
    register_validator_step(validate_complementary_business_rules)

    up = client.post(
        "/api/validations/upload",
        headers=admin_headers,
        files=[("files", ("lote_erros_calc.xml", XML_FINANCIAL_AND_BIZ_ISSUES, "application/xml"))],
    )
    assert up.status_code == 201, up.text
    job_id = up.json()["jobs"][0]["id"]
    detail = client.get(f"/api/validations/{job_id}", headers=admin_headers).json()

    codes = {f["code"] for f in detail["findings"]}
    assert "CALC-QTY-001" in codes
    assert "CALC-NEG-002" in codes
    assert "CALC-ITEM-001" in codes
    assert "CALC-GUIDE-001" in codes
    assert "BIZ-DOC-CNPJ" in codes
    assert "BIZ-DUP-001" in codes
    assert "BIZ-SEQ-001" in codes
    assert "BIZ-INT-001" in codes
    assert "HASH-001" in codes

    # Separate suggested copy must exist without altering original XML
    assert detail["has_suggested_copy"] is True
    orig_dl = client.get(f"/api/validations/{job_id}/download-original", headers=admin_headers)
    assert orig_dl.content == XML_FINANCIAL_AND_BIZ_ISSUES
    sugg_dl = client.get(
        f"/api/validations/{job_id}/download-original?suggested=true", headers=admin_headers
    )
    assert sugg_dl.status_code == 200
    assert b"<ans:valorTotalGeral>100.00</ans:valorTotalGeral>" in sugg_dl.content

    # LGPD on-demand purge removes encrypted XML while preserving anonymized report
    purge = client.post(f"/api/audit-lgpd/purge-job/{job_id}", headers=admin_headers)
    assert purge.status_code == 200
    after_purge_xml = client.get(f"/api/validations/{job_id}/xml", headers=admin_headers)
    assert after_purge_xml.status_code == 404
    after_purge_detail = client.get(f"/api/validations/{job_id}", headers=admin_headers).json()
    assert after_purge_detail["is_purged"] is True
    assert len(after_purge_detail["findings"]) > 0

    # LGPD policy update and audit log check
    pol_upd = client.put(
        "/api/audit-lgpd/policy",
        headers=admin_headers,
        json={
            "retention_days": 15,
            "zero_storage_mode": False,
            "max_upload_mb": 40,
            "auto_purge_enabled": True,
        },
    )
    assert pol_upd.status_code == 200
    assert pol_upd.json()["retention_days"] == 15

    logs = client.get("/api/audit-lgpd/logs", headers=admin_headers)
    assert logs.status_code == 200
    actions = {item["action"] for item in logs.json()["items"]}
    assert "LGPD_POLICY_UPDATED" in actions
    assert "LGPD_JOB_XML_PURGED" in actions
