from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Optional, Tuple

from lxml import etree
from sqlalchemy.orm import Session

from app.core.security import mask_sensitive_identifier
from app.modules.validator_engine.detector import (
    GUIDE_TAG_TO_LABEL,
    find_all_descendants_by_local,
    find_first_child_by_local,
    find_first_descendant_by_local,
    local_name,
    parse_decimal_safe,
)
from app.modules.validator_engine.domain import (
    DetectedMetadataDTO,
    FindingDTO,
    GuideSummaryDTO,
)
from app.modules.validator_engine.parser import ParsedXmlDocument

TWO_PLACES = Decimal("0.01")
TOLERANCE = Decimal("0.02")  # 2 centavos para diferenças legítimas de arredondamento acumulado

# Tabela 25 ANS - Código de Despesa em Outras Despesas
EXPENSE_CODE_BUCKET = {
    "01": "gases",
    "1": "gases",
    "02": "medications",
    "2": "medications",
    "03": "materials",
    "3": "materials",
    "05": "dailies",
    "5": "dailies",
    "07": "fees",
    "7": "fees",
    "08": "opme",
    "8": "opme",
}


def _q2(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _text_of(el: Optional[etree._Element]) -> Optional[str]:
    if el is None or el.text is None:
        return None
    s = el.text.strip()
    return s or None


def _parse_iso_date(text: Optional[str]) -> Optional[date]:
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


def _guide_number_of(guide_el: etree._Element) -> str:
    for tag in ("numeroGuiaPrestador", "numeroGuiaPrincipal", "numeroGuiaOperadora"):
        el = find_first_descendant_by_local(guide_el, tag)
        txt = _text_of(el)
        if txt:
            return txt
    return f"LINHA-{guide_el.sourceline or 0}"


def _fmt_brl(val: Decimal) -> str:
    return f"R$ {_q2(val):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def validate_financial_calculations(
    doc: ParsedXmlDocument,
    meta: DetectedMetadataDTO,
    _db: Optional[Session],
) -> dict:
    """
    Validate all monetary values, quantities, reduction/addition factors, category subtotals,
    guide totals, and lot totals using exact Decimal arithmetic (ROUND_HALF_UP).
    Never modifies the original XML; generates a separate suggested XML copy if divergences exist.
    """
    guide_elements = find_all_descendants_by_local(doc.root, set(GUIDE_TAG_TO_LABEL.keys()))
    if not guide_elements:
        return {
            "findings": [],
            "guides": [],
            "calculated_total_value": meta.informed_total_value,
            "check_incomplete": False,
        }

    findings: List[FindingDTO] = []
    guides: List[GuideSummaryDTO] = []
    suggested_changes: List[Dict[str, str]] = []
    suggested_tree = copy.deepcopy(doc.root)
    suggested_guides = find_all_descendants_by_local(suggested_tree, set(GUIDE_TAG_TO_LABEL.keys()))

    lot_calculated_total = Decimal("0.00")
    lot_informed_guides_sum = Decimal("0.00")

    for idx, guide_el in enumerate(guide_elements):
        g_tag = local_name(guide_el)
        g_label = GUIDE_TAG_TO_LABEL.get(g_tag, g_tag)
        g_num = _guide_number_of(guide_el)
        op_guide_num = _text_of(find_first_descendant_by_local(guide_el, "numeroGuiaOperadora"))

        card_raw = _text_of(find_first_descendant_by_local(guide_el, "numeroCarteira"))
        card_masked = mask_sensitive_identifier(card_raw)

        exec_date: Optional[date] = None
        for dt_tag in ("dataAtendimento", "dataExecucao", "dataRealizacao", "dataInicioFaturamento"):
            dt_val = _parse_iso_date(_text_of(find_first_descendant_by_local(guide_el, dt_tag)))
            if dt_val:
                exec_date = dt_val
                break

        # 1. Inspect executed procedures (procedimentoExecutado / procedimentoRealizado)
        proc_items = find_all_descendants_by_local(
            guide_el, {"procedimentoExecutado", "procedimentoRealizado"}
        )
        calc_procedures_sum = Decimal("0.00")
        items_count = 0

        # Guia de Consulta has a single <dadosAtendimento><procedimento><valorProcedimento>
        if g_tag == "guiaConsulta" and not proc_items:
            val_el = find_first_descendant_by_local(guide_el, "valorProcedimento")
            val_dec = parse_decimal_safe(_text_of(val_el))
            if val_dec is not None:
                items_count = 1
                if val_dec < Decimal("0.00"):
                    findings.append(
                        FindingDTO(
                            code="CALC-NEG-001",
                            category="FINANCEIRO",
                            severity="ERRO_CRITICO",
                            guide_number=g_num,
                            field_name="valorProcedimento",
                            xml_line=val_el.sourceline if val_el is not None else guide_el.sourceline,
                            rule_violated="Proibição de Valores Negativos",
                            description=f"Valor negativo informado na Guia de Consulta ({_fmt_brl(val_dec)}).",
                            explanation="O Padrão TISS não admite valores monetários negativos em procedimentos executados.",
                            suggested_fix="Informe um valor monetário maior ou igual a zero com duas casas decimais.",
                            normative_reference="Padrão TISS ANS - Componente de Conteúdo e Estrutura (Guia de Consulta)",
                        )
                    )
                calc_procedures_sum = _q2(val_dec)

        for item_el in proc_items:
            items_count += 1
            qty_el = find_first_child_by_local(item_el, "quantidadeExecutada")
            unit_el = find_first_child_by_local(item_el, "valorUnitario")
            factor_el = find_first_child_by_local(item_el, "reducaoAcrescimo")
            total_el = find_first_child_by_local(item_el, "valorTotal")

            qty = parse_decimal_safe(_text_of(qty_el))
            unit = parse_decimal_safe(_text_of(unit_el))
            factor = parse_decimal_safe(_text_of(factor_el))
            item_total = parse_decimal_safe(_text_of(total_el))

            if qty is not None and qty <= Decimal("0"):
                findings.append(
                    FindingDTO(
                        code="CALC-QTY-001",
                        category="FINANCEIRO",
                        severity="ERRO_CRITICO",
                        guide_number=g_num,
                        field_name="quantidadeExecutada",
                        xml_line=qty_el.sourceline if qty_el is not None else item_el.sourceline,
                        rule_violated="Quantidade Executada Positiva",
                        description=f"Quantidade executada inválida ({qty}) no procedimento da guia {g_num}.",
                        explanation="Quantidades zeradas ou negativas causam rejeição imediata ou glosa integral na operadora.",
                        suggested_fix="Informe quantidade executada maior que zero ou remova o item não realizado.",
                        normative_reference="Padrão TISS ANS - Regras de Faturamento de Procedimentos",
                    )
                )

            if unit is not None and unit < Decimal("0"):
                findings.append(
                    FindingDTO(
                        code="CALC-NEG-001",
                        category="FINANCEIRO",
                        severity="ERRO_CRITICO",
                        guide_number=g_num,
                        field_name="valorUnitario",
                        xml_line=unit_el.sourceline if unit_el is not None else item_el.sourceline,
                        rule_violated="Proibição de Valor Unitário Negativo",
                        description=f"Valor unitário negativo ({_fmt_brl(unit)}) informado na guia {g_num}.",
                        explanation="Valores unitários não podem ser negativos no faturamento TISS.",
                        suggested_fix="Corrija o valor unitário para um número positivo.",
                        normative_reference="Padrão TISS ANS - Componente de Conteúdo e Estrutura",
                    )
                )

            if item_total is not None and item_total < Decimal("0"):
                findings.append(
                    FindingDTO(
                        code="CALC-NEG-002",
                        category="FINANCEIRO",
                        severity="ERRO_CRITICO",
                        guide_number=g_num,
                        field_name="valorTotal",
                        xml_line=total_el.sourceline if total_el is not None else item_el.sourceline,
                        rule_violated="Proibição de Valor Total Negativo",
                        description=f"Valor total do item negativo ({_fmt_brl(item_total)}) na guia {g_num}.",
                        explanation="O valor total de um procedimento executado não pode ser negativo.",
                        suggested_fix="Recalcule o valor total multiplicando quantidade x valor unitário x fator.",
                        normative_reference="Padrão TISS ANS - Componente de Conteúdo e Estrutura",
                    )
                )

            if qty is not None and unit is not None:
                eff_factor = factor if (factor is not None and factor > Decimal("0")) else Decimal("1.00")
                expected_total = _q2(qty * unit * eff_factor)
                calc_procedures_sum += expected_total

                if item_total is not None and abs(_q2(item_total) - expected_total) > TOLERANCE:
                    findings.append(
                        FindingDTO(
                            code="CALC-ITEM-001",
                            category="FINANCEIRO",
                            severity="ALERTA",
                            guide_number=g_num,
                            field_name="procedimentoExecutado/valorTotal",
                            xml_line=total_el.sourceline if total_el is not None else item_el.sourceline,
                            rule_violated="Conferência Aritmética de Item (Qtd × Unitário × Fator)",
                            description=(
                                f"Divergência no item da guia {g_num}: informado {_fmt_brl(item_total)}, "
                                f"calculado {_fmt_brl(expected_total)} "
                                f"({qty} × {_fmt_brl(unit)} × fator {eff_factor})."
                            ),
                            explanation="Diferenças entre o valor total do item e o produto exato geram glosa automática por divergência de cálculo.",
                            suggested_fix=f"Ajuste <valorTotal> para {expected_total:.2f} ou revise quantidade/fator de redução/acréscimo.",
                            normative_reference="Padrão TISS ANS - Regras de Cálculo de Procedimentos",
                        )
                    )
            elif item_total is not None:
                calc_procedures_sum += _q2(item_total)

        # 2. Inspect Outras Despesas (diárias, taxas, materiais, medicamentos, OPME, gases)
        expense_buckets: Dict[str, Decimal] = {
            "dailies": Decimal("0.00"),
            "fees": Decimal("0.00"),
            "materials": Decimal("0.00"),
            "medications": Decimal("0.00"),
            "opme": Decimal("0.00"),
            "gases": Decimal("0.00"),
            "other": Decimal("0.00"),
        }
        expense_items = find_all_descendants_by_local(guide_el, {"despesa"})
        for exp_el in expense_items:
            items_count += 1
            cod_desp = _text_of(find_first_child_by_local(exp_el, "codigoDespesa")) or ""
            bucket = EXPENSE_CODE_BUCKET.get(cod_desp, "other")

            serv = find_first_child_by_local(exp_el, "servicosExecutados")
            container = serv if serv is not None else exp_el

            qty_el = find_first_child_by_local(container, "quantidadeExecutada")
            unit_el = find_first_child_by_local(container, "valorUnitario")
            factor_el = find_first_child_by_local(container, "reducaoAcrescimo")
            total_el = find_first_child_by_local(container, "valorTotal")

            qty = parse_decimal_safe(_text_of(qty_el))
            unit = parse_decimal_safe(_text_of(unit_el))
            factor = parse_decimal_safe(_text_of(factor_el))
            exp_total = parse_decimal_safe(_text_of(total_el))

            if qty is not None and qty <= Decimal("0"):
                findings.append(
                    FindingDTO(
                        code="CALC-QTY-001",
                        category="FINANCEIRO",
                        severity="ERRO_CRITICO",
                        guide_number=g_num,
                        field_name="outrasDespesas/quantidadeExecutada",
                        xml_line=qty_el.sourceline if qty_el is not None else exp_el.sourceline,
                        rule_violated="Quantidade Positiva em Outras Despesas",
                        description=f"Quantidade inválida ({qty}) em despesa da guia {g_num}.",
                        explanation="Itens de outras despesas (materiais, medicamentos, diárias, OPME) exigem quantidade maior que zero.",
                        suggested_fix="Informe quantidade executada positiva.",
                        normative_reference="Padrão TISS ANS - Anexo de Outras Despesas",
                    )
                )

            if (unit is not None and unit < Decimal("0")) or (exp_total is not None and exp_total < Decimal("0")):
                findings.append(
                    FindingDTO(
                        code="CALC-NEG-001",
                        category="FINANCEIRO",
                        severity="ERRO_CRITICO",
                        guide_number=g_num,
                        field_name="outrasDespesas/valorTotal",
                        xml_line=total_el.sourceline if total_el is not None else exp_el.sourceline,
                        rule_violated="Proibição de Valores Negativos em Outras Despesas",
                        description=f"Valor negativo detectado em Outras Despesas na guia {g_num}.",
                        explanation="Valores negativos em materiais, medicamentos, taxas ou OPME não são aceitos no Padrão TISS.",
                        suggested_fix="Revise os valores unitário e total desta despesa.",
                        normative_reference="Padrão TISS ANS - Anexo de Outras Despesas",
                    )
                )

            if qty is not None and unit is not None:
                eff_factor = factor if (factor is not None and factor > Decimal("0")) else Decimal("1.00")
                expected_exp = _q2(qty * unit * eff_factor)
                expense_buckets[bucket] += expected_exp

                if exp_total is not None and abs(_q2(exp_total) - expected_exp) > TOLERANCE:
                    findings.append(
                        FindingDTO(
                            code="CALC-ITEM-002",
                            category="FINANCEIRO",
                            severity="ALERTA",
                            guide_number=g_num,
                            field_name="outrasDespesas/valorTotal",
                            xml_line=total_el.sourceline if total_el is not None else exp_el.sourceline,
                            rule_violated="Conferência Aritmética de Outras Despesas",
                            description=(
                                f"Divergência em despesa (cód. {cod_desp or 'N/I'}) da guia {g_num}: "
                                f"informado {_fmt_brl(exp_total)}, calculado {_fmt_brl(expected_exp)}."
                            ),
                            explanation="O total da despesa difere de quantidade × valor unitário × fator.",
                            suggested_fix=f"Ajuste <valorTotal> da despesa para {expected_exp:.2f}.",
                            normative_reference="Padrão TISS ANS - Tabela 25 e Regras de Outras Despesas",
                        )
                    )
            elif exp_total is not None:
                expense_buckets[bucket] += _q2(exp_total)

        # 3. Compare Guide Informed Subtotals & Total Geral vs Calculated Sum
        val_total_block = find_first_child_by_local(guide_el, "valorTotal")

        def _informed_sub(tag_name: str) -> Decimal:
            if val_total_block is None:
                return Decimal("0.00")
            el = find_first_child_by_local(val_total_block, tag_name)
            dec = parse_decimal_safe(_text_of(el))
            return _q2(dec) if dec is not None else Decimal("0.00")

        inf_proc = _informed_sub("valorProcedimentos")
        inf_dailies = _informed_sub("valorDiarias")
        inf_fees = _informed_sub("valorTaxasAlugueis")
        inf_mat = _informed_sub("valorMateriais")
        inf_med = _informed_sub("valorMedicamentos")
        inf_opme = _informed_sub("valorOPME")
        inf_gases = _informed_sub("valorGasesMedicinais")
        inf_total_el = (
            find_first_child_by_local(val_total_block, "valorTotalGeral")
            if val_total_block is not None
            else None
        )
        inf_total = parse_decimal_safe(_text_of(inf_total_el))

        # Special handling for Guia de Consulta & Honorários
        if inf_total is None and g_tag == "guiaConsulta":
            inf_total = calc_procedures_sum
            inf_proc = calc_procedures_sum
        elif inf_total is None and g_tag in ("guiaHonorarios", "guiaHonorarioIndividual"):
            hon_el = find_first_descendant_by_local(guide_el, "valorTotalHonorarios")
            inf_total = parse_decimal_safe(_text_of(hon_el)) or calc_procedures_sum
            inf_proc = inf_total
        elif inf_total is None:
            inf_total = Decimal("0.00")
        else:
            inf_total = _q2(inf_total)

        # Calculate expected guide total from items (if items exist) OR sum of declared subtotals
        calculated_from_items = _q2(
            calc_procedures_sum
            + expense_buckets["dailies"]
            + expense_buckets["fees"]
            + expense_buckets["materials"]
            + expense_buckets["medications"]
            + expense_buckets["opme"]
            + expense_buckets["gases"]
            + expense_buckets["other"]
        )
        sum_of_declared_subtotals = _q2(
            inf_proc + inf_dailies + inf_fees + inf_mat + inf_med + inf_opme + inf_gases
        )

        # Choose most reliable reference: if items were present, compare against items; else compare subtotals
        calculated_guide_total = (
            calculated_from_items if items_count > 0 else sum_of_declared_subtotals
        )

        # Check subtotal vs valorTotalGeral internal consistency
        if (
            val_total_block is not None
            and sum_of_declared_subtotals > Decimal("0.00")
            and abs(inf_total - sum_of_declared_subtotals) > TOLERANCE
        ):
            findings.append(
                FindingDTO(
                    code="CALC-SUB-001",
                    category="FINANCEIRO",
                    severity="ALERTA",
                    guide_number=g_num,
                    field_name="valorTotal/valorTotalGeral",
                    xml_line=inf_total_el.sourceline if inf_total_el is not None else val_total_block.sourceline,
                    rule_violated="Somatório dos Subtotais da Guia",
                    description=(
                        f"Na guia {g_num}, o valorTotalGeral ({_fmt_brl(inf_total)}) diverge da soma "
                        f"dos subtotais declarados ({_fmt_brl(sum_of_declared_subtotals)})."
                    ),
                    explanation=(
                        "O campo <valorTotalGeral> deve corresponder exatamente à soma de procedimentos, "
                        "diárias, taxas/aluguéis, materiais, medicamentos, OPME e gases medicinais."
                    ),
                    suggested_fix=f"Atualize <valorTotalGeral> na cópia corrigida para {sum_of_declared_subtotals:.2f}.",
                    normative_reference="Padrão TISS ANS - Regras de Totalização de Guias",
                )
            )

        has_divergence = abs(inf_total - calculated_guide_total) > TOLERANCE
        if has_divergence:
            findings.append(
                FindingDTO(
                    code="CALC-GUIDE-001",
                    category="FINANCEIRO",
                    severity="ALERTA",
                    guide_number=g_num,
                    field_name="valorTotal/valorTotalGeral",
                    xml_line=inf_total_el.sourceline if inf_total_el is not None else guide_el.sourceline,
                    rule_violated="Conferência do Total Geral da Guia vs Itens Assistenciais",
                    description=(
                        f"Valor total da guia {g_num} ({_fmt_brl(inf_total)}) difere da soma dos itens "
                        f"assistenciais ({_fmt_brl(calculated_guide_total)})."
                    ),
                    explanation="Divergências entre os itens detalhados e o total geral da guia são uma das principais causas de glosa administrativa.",
                    suggested_fix=f"Ajuste o total da guia para {calculated_guide_total:.2f} (verifique também a cópia separada com sugestões).",
                    normative_reference="Padrão TISS ANS - Conferência de Valores de Lote e Guias",
                )
            )
            # Apply suggested fix ONLY to the separate copy (never original)
            if idx < len(suggested_guides):
                s_vt = find_first_child_by_local(suggested_guides[idx], "valorTotal")
                if s_vt is not None:
                    s_gt = find_first_child_by_local(s_vt, "valorTotalGeral")
                    if s_gt is not None:
                        s_gt.text = f"{calculated_guide_total:.2f}"
                        suggested_changes.append(
                            {
                                "guide_number": g_num,
                                "field": "valorTotal/valorTotalGeral",
                                "original": f"{inf_total:.2f}",
                                "suggested": f"{calculated_guide_total:.2f}",
                            }
                        )

        lot_calculated_total += calculated_guide_total
        lot_informed_guides_sum += inf_total

        guides.append(
            GuideSummaryDTO(
                guide_number=g_num,
                operator_guide_number=op_guide_num,
                guide_type=g_label,
                beneficiary_card_masked=card_masked,
                execution_date=exec_date,
                procedures_count=items_count,
                informed_procedures_value=inf_proc if inf_proc > 0 else calc_procedures_sum,
                informed_dailies_value=inf_dailies if inf_dailies > 0 else expense_buckets["dailies"],
                informed_fees_value=inf_fees if inf_fees > 0 else expense_buckets["fees"],
                informed_materials_value=inf_mat if inf_mat > 0 else expense_buckets["materials"],
                informed_medications_value=inf_med if inf_med > 0 else expense_buckets["medications"],
                informed_opme_value=inf_opme if inf_opme > 0 else expense_buckets["opme"],
                informed_gases_value=inf_gases if inf_gases > 0 else expense_buckets["gases"],
                informed_total_value=inf_total,
                calculated_total_value=calculated_guide_total,
                has_divergence=has_divergence,
            )
        )

    # 4. Lot total consistency check (when explicit valorTotalLote exists)
    lot_total_el = find_first_descendant_by_local(doc.root, "valorTotalLote")
    if lot_total_el is not None:
        explicit_lot_val = parse_decimal_safe(_text_of(lot_total_el))
        if explicit_lot_val is not None and abs(_q2(explicit_lot_val) - _q2(lot_calculated_total)) > TOLERANCE:
            findings.append(
                FindingDTO(
                    code="CALC-LOT-001",
                    category="FINANCEIRO",
                    severity="ALERTA",
                    field_name="valorTotalLote",
                    xml_line=lot_total_el.sourceline,
                    rule_violated="Conferência do Valor Total do Lote",
                    description=(
                        f"Valor total do lote informado ({_fmt_brl(explicit_lot_val)}) diverge do somatório "
                        f"calculado das {len(guides)} guia(s) ({_fmt_brl(lot_calculated_total)})."
                    ),
                    explanation="O total declarado no lote deve coincidir com a soma dos totais das guias que o compõem.",
                    suggested_fix=f"Atualize <valorTotalLote> para {_q2(lot_calculated_total):.2f}.",
                    normative_reference="Padrão TISS ANS - Totalização de Lote de Guias",
                )
            )
            s_lt = find_first_descendant_by_local(suggested_tree, "valorTotalLote")
            if s_lt is not None:
                s_lt.text = f"{_q2(lot_calculated_total):.2f}"
                suggested_changes.append(
                    {
                        "guide_number": "LOTE",
                        "field": "valorTotalLote",
                        "original": f"{_q2(explicit_lot_val):.2f}",
                        "suggested": f"{_q2(lot_calculated_total):.2f}",
                    }
                )

    suggested_bytes: Optional[bytes] = None
    if suggested_changes:
        suggested_bytes = etree.tostring(
            suggested_tree,
            xml_declaration=True,
            encoding=doc.declared_encoding or "UTF-8",
            pretty_print=False,
        )

    return {
        "findings": findings,
        "guides": guides,
        "calculated_total_value": _q2(lot_calculated_total),
        "suggested_xml_bytes": suggested_bytes,
        "suggested_changes_summary": suggested_changes,
        "check_incomplete": False,
    }
