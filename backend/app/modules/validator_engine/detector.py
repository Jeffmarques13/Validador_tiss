from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple

from lxml import etree

from app.modules.validator_engine.domain import DetectedMetadataDTO

OFFICIAL_TISS_NAMESPACE = "http://www.ans.gov.br/padroes/tiss/schemas"

GUIDE_TAG_TO_LABEL: Dict[str, str] = {
    "guiaConsulta": "Guia de Consulta",
    "guiaSP-SADT": "Guia SP/SADT",
    "guiaResumoInternacao": "Guia de Resumo de Internação",
    "guiaHonorarios": "Guia de Honorários Individuais",
    "guiaHonorarioIndividual": "Guia de Honorários Individuais",
    "guiaOdonto": "Guia Odontológica",
    "guiaCobOdonto": "Guia Odontológica",
    "guiaOutrasDespesas": "Guia de Outras Despesas",
    "guiaSolicitacaoInternacao": "Solicitação de Internação",
    "guiaSolicitacaoSP-SADT": "Solicitação SP/SADT",
    "guiaSolicitacaoOdonto": "Solicitação Odontológica",
    "guiaRecursoGlosa": "Recurso de Glosa",
    "guiaRecursoGlosaOdonto": "Recurso de Glosa Odontológica",
    "guiaMonitoramento": "Guia de Monitoramento TISS",
}

MESSAGE_BODY_TAG_TO_TYPE: Dict[str, str] = {
    "loteGuias": "Lote de Guias",
    "solicitacaoProcedimento": "Solicitação de Procedimentos",
    "solicitacaoDemonstrativoRetorno": "Solicitação de Demonstrativo de Retorno",
    "solicitacaoStatusProtocolo": "Solicitação de Status de Protocolo",
    "solicitacaoStatusAutorizacao": "Solicitação de Status de Autorização",
    "recursoGlosa": "Recurso de Glosa",
    "loteRecursoGlosa": "Recurso de Glosa",
    "cancelaGuia": "Cancelamento de Guia",
    "verificaElegibilidade": "Verificação de Elegibilidade",
    "comunicacaoBeneficiario": "Comunicação de Internação/Alta de Beneficiário",
    "demonstrativoRetorno": "Demonstrativo de Retorno",
    "autorizacaoServicos": "Autorização de Serviços",
    "autorizacaoProcedimento": "Autorização de Procedimentos",
    "protocoloRecebimento": "Protocolo de Recebimento",
    "recebimentoRecursoGlosa": "Recebimento de Recurso de Glosa",
    "respostaElegibilidade": "Resposta de Elegibilidade",
    "situacaoAutorizacao": "Situação de Autorização",
    "situacaoProtocolo": "Situação de Protocolo",
    "loteAnexo": "Lote de Anexos Clínicos",
}

SCHEMA_VERSION_HINT_RE = re.compile(r"tiss(?:Monitoramento)?V?(\d+)[_.](\d+)[_.](\d+)", re.IGNORECASE)


def local_name(element: etree._Element) -> str:
    if not isinstance(element.tag, str):
        return ""
    if "}" in element.tag:
        return element.tag.split("}", 1)[1]
    return element.tag


def namespace_of(element: etree._Element) -> Optional[str]:
    if not isinstance(element.tag, str):
        return None
    if element.tag.startswith("{") and "}" in element.tag:
        return element.tag[1:].split("}", 1)[0]
    return None


def find_first_child_by_local(parent: etree._Element, name: str) -> Optional[etree._Element]:
    for child in parent:
        if local_name(child) == name:
            return child
    return None


def find_first_descendant_by_local(parent: etree._Element, name: str) -> Optional[etree._Element]:
    for el in parent.iter():
        if el is not parent and local_name(el) == name:
            return el
    return None


def find_all_descendants_by_local(parent: etree._Element, names: set[str]) -> List[etree._Element]:
    results: List[etree._Element] = []
    for el in parent.iter():
        if el is not parent and local_name(el) in names:
            results.append(el)
    return results


def parse_decimal_safe(text: Optional[str]) -> Optional[Decimal]:
    if text is None:
        return None
    cleaned = text.strip().replace(",", ".")
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def normalize_tiss_version_code(raw: Optional[str]) -> Optional[str]:
    """
    Normalize version codes such as '4.03.00' or '04.03.00' or '3.05.00' into canonical '04.03.00' / '03.05.00' / '01.06.00',
    while preserving 3-part major.minor.patch representation used in ANS catalogs.
    """
    if not raw:
        return None
    cleaned = raw.strip().replace("_", ".")
    parts = cleaned.split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        major = f"{int(parts[0]):02d}"
        minor = f"{int(parts[1]):02d}"
        patch = f"{int(parts[2]):02d}"
        return f"{major}.{minor}.{patch}"
    return cleaned


def format_display_version(normalized: Optional[str], raw: Optional[str]) -> Optional[str]:
    if not normalized:
        return raw
    parts = normalized.split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{int(parts[0])}.{int(parts[1]):02d}.{int(parts[2]):02d}"
    return normalized


def _extract_party_identifier(party_el: Optional[etree._Element]) -> Optional[str]:
    if party_el is None:
        return None
    for candidate in ("registroANS", "CNPJ", "codigoPrestadorNaOperadora", "cpfContratado", "CPF"):
        found = find_first_descendant_by_local(party_el, candidate)
        if found is not None and found.text and found.text.strip():
            return f"{candidate}:{found.text.strip()}"
    return None


def _extract_guide_total_value(guide_el: etree._Element) -> Optional[Decimal]:
    """Locate total geral informed on a TISS guide across TISS 3.x and 4.x layouts."""
    for total_container_name in ("valorTotal", "valorTotalGeral", "totalGeral"):
        container = find_first_descendant_by_local(guide_el, total_container_name)
        if container is not None:
            if container.text and container.text.strip():
                val = parse_decimal_safe(container.text)
                if val is not None:
                    return val
            geral = find_first_child_by_local(container, "valorTotalGeral")
            if geral is not None and geral.text:
                val = parse_decimal_safe(geral.text)
                if val is not None:
                    return val

    # Guia de Consulta uses procedimento/valorProcedimento directly when valorTotal is absent
    if local_name(guide_el) == "guiaConsulta":
        proc_val_el = find_first_descendant_by_local(guide_el, "valorProcedimento")
        if proc_val_el is not None and proc_val_el.text:
            return parse_decimal_safe(proc_val_el.text)

    # Guia de Honorários uses valorTotalHonorarios
    hon_val_el = find_first_descendant_by_local(guide_el, "valorTotalHonorarios")
    if hon_val_el is not None and hon_val_el.text:
        return parse_decimal_safe(hon_val_el.text)

    return None


def detect_tiss_metadata(root: etree._Element) -> DetectedMetadataDTO:
    """
    Inspect a parsed XML root element and automatically identify:
    - TISS version & component family (Comunicação 3.x/4.x vs Monitoramento 1.x)
    - Namespace & schemaLocation hints
    - Transaction type, Message type, and Guide modalities
    - Lot number, Guide count, Informed Total Value, Epilogue Hash, and Digital Signature
    """
    root_name = local_name(root)
    ns_uri = namespace_of(root)

    schema_loc: Optional[str] = None
    for attr_key, attr_val in root.attrib.items():
        if attr_key.endswith("schemaLocation") or attr_key.endswith("noNamespaceSchemaLocation"):
            schema_loc = attr_val.strip()
            break

    cabecalho = find_first_child_by_local(root, "cabecalho")
    raw_version: Optional[str] = None
    transaction_type: Optional[str] = None
    sender_id: Optional[str] = None
    receiver_id: Optional[str] = None

    if cabecalho is not None:
        for ver_tag in ("Padrao", "versaoPadrao"):
            ver_el = find_first_descendant_by_local(cabecalho, ver_tag)
            if ver_el is not None and ver_el.text and ver_el.text.strip():
                raw_version = ver_el.text.strip()
                break

        tipo_el = find_first_descendant_by_local(cabecalho, "tipoTransacao")
        if tipo_el is not None and tipo_el.text and tipo_el.text.strip():
            transaction_type = tipo_el.text.strip()

        sender_id = _extract_party_identifier(find_first_child_by_local(cabecalho, "origem"))
        receiver_id = _extract_party_identifier(find_first_child_by_local(cabecalho, "destino"))

    if not raw_version and schema_loc:
        m = SCHEMA_VERSION_HINT_RE.search(schema_loc)
        if m:
            raw_version = f"{int(m.group(1))}.{int(m.group(2)):02d}.{int(m.group(3)):02d}"

    normalized_ver = normalize_tiss_version_code(raw_version)

    # Determine component family (COMUNICACAO vs MONITORAMENTO)
    is_monitoramento = (
        root_name in ("mensagemEnvioANS", "mensagemMonitoramento")
        or (transaction_type and "MONITORAMENTO" in transaction_type.upper())
        or (schema_loc and "monitoramento" in schema_loc.lower())
        or (normalized_ver and normalized_ver.startswith("01."))
    )
    component_family = (
        "MONITORAMENTO"
        if is_monitoramento
        else ("COMUNICACAO" if root_name == "mensagemTISS" else "DESCONHECIDO")
    )

    # Identify message type
    message_type = "Mensagem TISS Não Reconhecida"
    if is_monitoramento:
        message_type = "Monitoramento TISS"
    else:
        for direction_tag in (
            "prestadorParaOperadora",
            "operadoraParaPrestador",
            "operadoraParaANS",
            "ansParaOperadora",
        ):
            dir_el = find_first_child_by_local(root, direction_tag)
            if dir_el is not None:
                for child in dir_el:
                    cname = local_name(child)
                    if cname in MESSAGE_BODY_TAG_TO_TYPE:
                        message_type = MESSAGE_BODY_TAG_TO_TYPE[cname]
                        break
                break

        if message_type == "Mensagem TISS Não Reconhecida" and transaction_type:
            message_type = transaction_type.replace("_", " ").title()

    # Extract lot number
    lot_number: Optional[str] = None
    for lot_tag in ("numeroLote", "protocoloRecebimento"):
        lot_el = find_first_descendant_by_local(root, lot_tag)
        if lot_el is not None and lot_el.text and lot_el.text.strip():
            lot_number = lot_el.text.strip()
            break

    # Extract guides, guide types, and sum informed values
    guide_elements = find_all_descendants_by_local(root, set(GUIDE_TAG_TO_LABEL.keys()))
    guide_types_found: List[str] = []
    guides_total = Decimal("0.00")
    has_any_guide_value = False

    for g_el in guide_elements:
        g_label = GUIDE_TAG_TO_LABEL[local_name(g_el)]
        if g_label not in guide_types_found:
            guide_types_found.append(g_label)
        g_val = _extract_guide_total_value(g_el)
        if g_val is not None:
            guides_total += g_val
            has_any_guide_value = True

    # Also check explicit lot/protocol total value if declared at lot/demonstrativo level
    explicit_lot_total: Optional[Decimal] = None
    for lot_total_tag in ("valorTotalLote", "valorTotalProtocolo", "valorGeralProtocolo"):
        lt_el = find_first_descendant_by_local(root, lot_total_tag)
        if lt_el is not None and lt_el.text:
            explicit_lot_total = parse_decimal_safe(lt_el.text)
            if explicit_lot_total is not None:
                break

    informed_total: Optional[Decimal] = None
    if explicit_lot_total is not None:
        informed_total = explicit_lot_total.quantize(Decimal("0.01"))
    elif has_any_guide_value:
        informed_total = guides_total.quantize(Decimal("0.01"))

    primary_guide_type: Optional[str] = None
    if len(guide_types_found) == 1:
        primary_guide_type = guide_types_found[0]
    elif len(guide_types_found) > 1:
        primary_guide_type = "Múltiplos Tipos de Guia"

    # Epilogue hash & Digital signature
    epilogo = find_first_child_by_local(root, "epilogo")
    epilogue_hash: Optional[str] = None
    if epilogo is not None:
        hash_el = find_first_descendant_by_local(epilogo, "hash")
        if hash_el is not None and hash_el.text:
            epilogue_hash = hash_el.text.strip()

    has_sig = (
        find_first_child_by_local(root, "Signature") is not None
        or find_first_child_by_local(root, "assinaturaDigital") is not None
    )

    display_ver = format_display_version(normalized_ver, raw_version)

    return DetectedMetadataDTO(
        root_localname=root_name,
        namespace_uri=ns_uri,
        schema_location_hint=schema_loc,
        raw_version=display_ver,
        normalized_version=normalized_ver,
        component_family=component_family,
        transaction_type=transaction_type,
        message_type=message_type,
        primary_guide_type=primary_guide_type,
        guide_types_found=guide_types_found,
        lot_number=lot_number,
        sender_identifier=sender_id,
        receiver_identifier=receiver_id,
        guides_count=len(guide_elements),
        informed_total_value=informed_total,
        epilogue_hash_informed=epilogue_hash,
        has_digital_signature=has_sig,
    )
