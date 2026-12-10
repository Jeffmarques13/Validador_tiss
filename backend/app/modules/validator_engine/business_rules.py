from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Dict, List, Optional, Set

from lxml import etree
from sqlalchemy.orm import Session

from app.modules.validator_engine.detector import (
    GUIDE_TAG_TO_LABEL,
    find_all_descendants_by_local,
    find_first_child_by_local,
    find_first_descendant_by_local,
    local_name,
)
from app.modules.validator_engine.domain import DetectedMetadataDTO, FindingDTO
from app.modules.validator_engine.parser import ParsedXmlDocument

MD5_HEX_RE = re.compile(r"^[0-9a-fA-F]{32}$")
VALID_UF_CODES = {
    "11", "12", "13", "14", "15", "16", "17", "21", "22", "23", "24", "25", "26", "27",
    "28", "29", "31", "32", "33", "35", "41", "42", "43", "50", "51", "52", "53",
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA",
    "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}
# Tabela 26 ANS - Conselhos Profissionais (códigos TISS 3.x / 4.x)
VALID_COUNCIL_CODES = {
    "01", "02", "03", "04", "05", "06", "07", "08", "09", "10",
    "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "CRAS", "COREN", "CRF", "CRFA", "CREFITO", "CRM", "CRN", "CRO", "CRP", "OUT",
}


def is_valid_cpf(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    s1 = sum(int(digits[i]) * (10 - i) for i in range(9))
    d1 = (s1 * 10) % 11
    d1 = 0 if d1 == 10 else d1
    if d1 != int(digits[9]):
        return False
    s2 = sum(int(digits[i]) * (11 - i) for i in range(10))
    d2 = (s2 * 10) % 11
    d2 = 0 if d2 == 10 else d2
    return d2 == int(digits[10])


def is_valid_cnpj(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    if len(digits) != 14 or len(set(digits)) == 1:
        return False
    w1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    s1 = sum(int(digits[i]) * w1[i] for i in range(12))
    r1 = s1 % 11
    d1 = 0 if r1 < 2 else 11 - r1
    if d1 != int(digits[12]):
        return False
    w2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    s2 = sum(int(digits[i]) * w2[i] for i in range(13))
    r2 = s2 % 11
    d2 = 0 if r2 < 2 else 11 - r2
    return d2 == int(digits[13])


def is_valid_cns(value: str) -> bool:
    """Validate 15-digit Cartão Nacional de Saúde (DATASUS / MS official modulo-11 algorithm)."""
    digits = re.sub(r"\D", "", value)
    if len(digits) != 15:
        return False
    first = digits[0]
    if first in ("1", "2"):
        pis = digits[:11]
        total = sum(int(pis[i]) * (15 - i) for i in range(11))
        rem = total % 11
        dv = 11 - rem
        if dv == 11:
            dv = 0
        if dv == 10:
            total += 2
            rem = total % 11
            dv = 11 - rem
            expected = f"{pis}001{dv}"
        else:
            expected = f"{pis}000{dv}"
        return digits == expected
    if first in ("7", "8", "9"):
        total = sum(int(digits[i]) * (15 - i) for i in range(15))
        return total % 11 == 0
    return False


def compute_tiss_epilogue_md5(root: etree._Element) -> str:
    """
    Compute the official ANS TISS epilogue MD5 hash:
    concatenation of all leaf element text values inside <cabecalho> and message body
    (excluding <epilogo> and <Signature>/<assinaturaDigital>), encoded in ISO-8859-1.
    """
    chunks: List[str] = []

    def _walk(node: etree._Element) -> None:
        name = local_name(node)
        if name in ("epilogo", "Signature", "assinaturaDigital"):
            return
        if len(node) == 0:
            if node.text:
                chunks.append(node.text)
        else:
            for child in node:
                if isinstance(child.tag, str):
                    _walk(child)

    for child in root:
        if isinstance(child.tag, str):
            _walk(child)

    concatenated = "".join(chunks)
    return hashlib.md5(concatenated.encode("iso-8859-1", errors="ignore")).hexdigest()


def _parse_date_safe(text: Optional[str]) -> Optional[date]:
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


def _guide_number(guide_el: etree._Element) -> str:
    for tag in ("numeroGuiaPrestador", "numeroGuiaPrincipal", "numeroGuiaOperadora"):
        el = find_first_descendant_by_local(guide_el, tag)
        if el is not None and el.text and el.text.strip():
            return el.text.strip()
    return f"LINHA-{guide_el.sourceline or 0}"


def validate_complementary_business_rules(
    doc: ParsedXmlDocument,
    meta: DetectedMetadataDTO,
    _db: Optional[Session],
) -> dict:
    """
    Execute complementary TISS business rules (Section 5.4):
    - CPF, CNPJ, and CNS check-digit validation
    - Duplicate guide numbers within the same lot
    - Procedure sequence numbers (sequencialItem) per guide
    - Modality-specific date consistency (Internação vs SP/SADT vs Consulta)
    - Professional council & UF checks
    - IBGE municipality code format (7 digits)
    - TISS epilogue MD5 hash verification
    """
    findings: List[FindingDTO] = []

    # 1. Transaction registration date
    tx_date_el = find_first_descendant_by_local(doc.root, "dataRegistroTransacao")
    tx_date = _parse_date_safe(tx_date_el.text if tx_date_el is not None else None)

    # 2. CPF / CNPJ / CNS validation across the XML
    cpf_tags = {"cpfContratado", "CPF", "cpfProfissional", "cpfExecutante"}
    cnpj_tags = {"cnpjContratado", "CNPJ", "cnpjLocalExecutante"}
    cns_tags = {"numeroCNS", "cns"}

    for el in doc.root.iter():
        if not isinstance(el.tag, str) or not el.text or not el.text.strip():
            continue
        tag = local_name(el)
        val = el.text.strip()

        if tag in cpf_tags and not is_valid_cpf(val):
            findings.append(
                FindingDTO(
                    code="BIZ-DOC-CPF",
                    category="NEGOCIO",
                    severity="ERRO_ESTRUTURAL",
                    field_name=tag,
                    xml_line=el.sourceline,
                    rule_violated="Dígito Verificador de CPF (Receita Federal)",
                    description=f"CPF inválido informado na tag <{tag}>.",
                    explanation="O número de CPF informado não satisfaz o algoritmo oficial de dígitos verificadores.",
                    suggested_fix="Corrija o CPF com 11 dígitos válidos (sem pontuação).",
                    normative_reference="Padrão TISS ANS - Validação de Documentos de Identificação",
                )
            )
        elif tag in cnpj_tags and not is_valid_cnpj(val):
            findings.append(
                FindingDTO(
                    code="BIZ-DOC-CNPJ",
                    category="NEGOCIO",
                    severity="ERRO_ESTRUTURAL",
                    field_name=tag,
                    xml_line=el.sourceline,
                    rule_violated="Dígito Verificador de CNPJ (Receita Federal)",
                    description=f"CNPJ inválido informado na tag <{tag}>.",
                    explanation="O CNPJ do prestador/contratado não passa na validação oficial de dígitos verificadores.",
                    suggested_fix="Corrija o CNPJ com 14 dígitos válidos (sem máscara).",
                    normative_reference="Padrão TISS ANS - Identificação de Prestador",
                )
            )
        elif tag in cns_tags and not is_valid_cns(val):
            findings.append(
                FindingDTO(
                    code="BIZ-DOC-CNS",
                    category="NEGOCIO",
                    severity="ALERTA",
                    field_name=tag,
                    xml_line=el.sourceline,
                    rule_violated="Validação de Cartão Nacional de Saúde (CNS)",
                    description=f"CNS inválido informado na tag <{tag}>.",
                    explanation="O Cartão Nacional de Saúde (15 dígitos) não satisfaz o dígito verificador oficial do DATASUS/MS.",
                    suggested_fix="Confirme o CNS do beneficiário ou remova a tag opcional caso desconhecido.",
                    normative_reference="Padrão TISS ANS / Ministério da Saúde (Algoritmo CNS)",
                )
            )
        elif tag == "codigoMunicipioIBGE":
            if not re.fullmatch(r"\d{7}", val):
                findings.append(
                    FindingDTO(
                        code="BIZ-IBGE-001",
                        category="NEGOCIO",
                        severity="ALERTA",
                        field_name=tag,
                        xml_line=el.sourceline,
                        rule_violated="Código de Município IBGE (7 dígitos)",
                        description=f"Código de município IBGE inválido ('{val}').",
                        explanation="Códigos municipais IBGE no Padrão TISS devem possuir exatamente 7 dígitos numéricos.",
                        suggested_fix="Informe o código IBGE oficial de 7 dígitos do município.",
                        normative_reference="Padrão TISS ANS - Tabela IBGE de Municípios",
                    )
                )
        elif tag == "conselhoProfissional" and val.upper() not in VALID_COUNCIL_CODES:
            findings.append(
                FindingDTO(
                    code="BIZ-PROF-001",
                    category="NEGOCIO",
                    severity="ALERTA",
                    field_name=tag,
                    xml_line=el.sourceline,
                    rule_violated="Tabela 26 ANS — Conselhos Profissionais",
                    description=f"Código de conselho profissional não reconhecido ('{val}').",
                    explanation="O conselho profissional deve utilizar código válido da Tabela 26 da ANS (ex.: 06/CRM, 02/COREN, 08/CRO).",
                    suggested_fix="Ajuste <conselhoProfissional> conforme Tabela 26 da ANS.",
                    normative_reference="Padrão TISS ANS - Tabela 26 (Conselhos Profissionais)",
                )
            )
        elif tag == "UF" and val.upper() not in VALID_UF_CODES:
            findings.append(
                FindingDTO(
                    code="BIZ-UF-001",
                    category="NEGOCIO",
                    severity="ALERTA",
                    field_name=tag,
                    xml_line=el.sourceline,
                    rule_violated="Tabela 59 ANS — Unidade da Federação (UF)",
                    description=f"Código de UF inválido ('{val}').",
                    explanation="O campo <UF> deve conter código IBGE de 2 dígitos (ex.: 35 para SP) ou sigla válida da UF.",
                    suggested_fix="Corrija o campo <UF> conforme Tabela 59 da ANS.",
                    normative_reference="Padrão TISS ANS - Tabela 59 (Unidade da Federação)",
                )
            )

    # 3. Guide-specific checks (separated strictly by guide modality!)
    guide_elements = find_all_descendants_by_local(doc.root, set(GUIDE_TAG_TO_LABEL.keys()))
    seen_guide_numbers: Set[str] = set()

    for guide_el in guide_elements:
        g_tag = local_name(guide_el)
        g_num = _guide_number(guide_el)

        # Duplicate guide number within same lot
        if g_num in seen_guide_numbers:
            findings.append(
                FindingDTO(
                    code="BIZ-DUP-001",
                    category="NEGOCIO",
                    severity="ERRO_CRITICO",
                    guide_number=g_num,
                    field_name="numeroGuiaPrestador",
                    xml_line=guide_el.sourceline,
                    rule_violated="Unicidade do Número da Guia no Lote",
                    description=f"Número de guia duplicado no mesmo lote: '{g_num}'.",
                    explanation="Cada guia dentro de um lote TISS deve possuir número único; duplicidades causam rejeição do lote ou glosa por duplicidade.",
                    suggested_fix="Atribua um número sequencial único em <numeroGuiaPrestador> para cada guia.",
                    normative_reference="Padrão TISS ANS - Componente Organizacional (Envio de Lote de Guias)",
                )
            )
        else:
            seen_guide_numbers.add(g_num)

        # Procedure sequence numbers (sequencialItem) uniqueness within guide
        seq_els = find_all_descendants_by_local(guide_el, {"sequencialItem"})
        seen_seqs: Set[str] = set()
        for seq_el in seq_els:
            seq_txt = (seq_el.text or "").strip()
            if not seq_txt:
                continue
            if seq_txt in seen_seqs:
                findings.append(
                    FindingDTO(
                        code="BIZ-SEQ-001",
                        category="NEGOCIO",
                        severity="ALERTA",
                        guide_number=g_num,
                        field_name="sequencialItem",
                        xml_line=seq_el.sourceline,
                        rule_violated="Sequencial Único de Procedimentos/Despesas na Guia",
                        description=f"Número sequencial de item duplicado ('{seq_txt}') na guia {g_num}.",
                        explanation="Os itens executados dentro de uma mesma guia devem ter <sequencialItem> únicos para rastreabilidade em recursos de glosa.",
                        suggested_fix="Renumere sequencialmente os elementos <sequencialItem> (1, 2, 3...) dentro da guia.",
                        normative_reference="Padrão TISS ANS - Componente de Conteúdo e Estrutura",
                    )
                )
            else:
                seen_seqs.add(seq_txt)

        # Modality-specific date rules: Internação ONLY
        if g_tag == "guiaResumoInternacao":
            dt_ini_el = find_first_descendant_by_local(guide_el, "dataInicioFaturamento")
            dt_fim_el = find_first_descendant_by_local(guide_el, "dataFinalFaturamento")
            dt_ini = _parse_date_safe(dt_ini_el.text if dt_ini_el is not None else None)
            dt_fim = _parse_date_safe(dt_fim_el.text if dt_fim_el is not None else None)

            if dt_ini and dt_fim and dt_ini > dt_fim:
                findings.append(
                    FindingDTO(
                        code="BIZ-INT-001",
                        category="NEGOCIO",
                        severity="ERRO_ESTRUTURAL",
                        guide_number=g_num,
                        field_name="dataInicioFaturamento / dataFinalFaturamento",
                        xml_line=dt_ini_el.sourceline if dt_ini_el is not None else guide_el.sourceline,
                        rule_violated="Coerência do Período de Internação",
                        description=(
                            f"Na guia de internação {g_num}, a data de início de faturamento ({dt_ini}) "
                            f"é posterior à data final ({dt_fim})."
                        ),
                        explanation="Em guias de Resumo de Internação, a data inicial do faturamento deve ser anterior ou igual à data final.",
                        suggested_fix="Corrija as datas do bloco <dadosInternacao>.",
                        normative_reference="Padrão TISS ANS - Guia de Resumo de Internação",
                    )
                )

        # Modality-specific date rules: Consulta & SP/SADT ONLY
        elif g_tag in ("guiaConsulta", "guiaSP-SADT"):
            if tx_date:
                for dt_tag in ("dataAtendimento", "dataExecucao"):
                    for d_el in find_all_descendants_by_local(guide_el, {dt_tag}):
                        d_val = _parse_date_safe(d_el.text)
                        if d_val and d_val > tx_date:
                            findings.append(
                                FindingDTO(
                                    code="BIZ-DATE-001",
                                    category="NEGOCIO",
                                    severity="ALERTA",
                                    guide_number=g_num,
                                    field_name=dt_tag,
                                    xml_line=d_el.sourceline,
                                    rule_violated="Data de Execução Anterior ou Igual à Data de Envio",
                                    description=(
                                        f"Na guia {g_num}, <{dt_tag}> ({d_val}) é posterior à data de registro "
                                        f"da transação ({tx_date})."
                                    ),
                                    explanation="Faturamentos enviados com data de execução futura costumam ser rejeitados na recepção da operadora.",
                                    suggested_fix="Verifique a data de atendimento/execução ou a data de registro do lote.",
                                    normative_reference="Padrão TISS ANS - Regras de Preenchimento de Guias",
                                )
                            )

    # 4. Epilogue MD5 Hash check
    if meta.epilogue_hash_informed:
        epilogo_el = find_first_child_by_local(doc.root, "epilogo")
        hash_el = find_first_descendant_by_local(epilogo_el, "hash") if epilogo_el is not None else None
        informed_hash = meta.epilogue_hash_informed.strip()

        if not MD5_HEX_RE.match(informed_hash):
            findings.append(
                FindingDTO(
                    code="HASH-002",
                    category="HASH",
                    severity="ERRO_ESTRUTURAL",
                    field_name="epilogo/hash",
                    xml_line=hash_el.sourceline if hash_el is not None else None,
                    rule_violated="Formato do Hash MD5 do Epílogo TISS",
                    description=f"O hash informado no epílogo ('{informed_hash}') não possui formato MD5 válido (32 caracteres hexadecimais).",
                    explanation="O elemento <epilogo><hash> deve conter exatamente 32 dígitos hexadecimais resultantes do cálculo MD5.",
                    suggested_fix="Recalcule o hash MD5 do conteúdo da mensagem conforme o Componente de Comunicação TISS.",
                    normative_reference="Padrão TISS ANS - Componente de Comunicação (Cálculo do Hash)",
                )
            )
        else:
            expected_md5 = compute_tiss_epilogue_md5(doc.root)
            if informed_hash.lower() != expected_md5.lower():
                findings.append(
                    FindingDTO(
                        code="HASH-001",
                        category="HASH",
                        severity="ALERTA",
                        field_name="epilogo/hash",
                        xml_line=hash_el.sourceline if hash_el is not None else None,
                        rule_violated="Integridade do Hash MD5 do Epílogo TISS",
                        description=(
                            f"Hash do epílogo divergente: informado '{informed_hash.lower()}', "
                            f"calculado '{expected_md5.lower()}'."
                        ),
                        explanation=(
                            "O hash MD5 garante integridade da mensagem TISS. Divergências ocorrem quando "
                            "o arquivo foi editado manualmente após a geração ou com codificação diferente de ISO-8859-1."
                        ),
                        suggested_fix=f"Atualize <epilogo><hash> para '{expected_md5}' ao regerar o arquivo no sistema de faturamento.",
                        normative_reference="Padrão TISS ANS - Componente de Comunicação (Epílogo / Hash MD5)",
                    )
                )

    return {
        "findings": findings,
        "check_incomplete": False,
    }
