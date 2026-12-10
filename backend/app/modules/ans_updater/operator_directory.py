from __future__ import annotations

import csv
import io
from typing import Dict


class OperatorDirectoryError(ValueError):
    pass


def parse_operator_directory(content: bytes) -> Dict[str, str]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise OperatorDirectoryError("O arquivo de operadoras ANS não possui codificação reconhecida.") from exc

    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    required_columns = {"REGISTRO_OPERADORA", "RAZAO_SOCIAL", "NOME_FANTASIA"}
    if not reader.fieldnames or not required_columns.issubset(reader.fieldnames):
        raise OperatorDirectoryError("O arquivo de operadoras ANS não contém as colunas esperadas.")

    operators: Dict[str, str] = {}
    for row in reader:
        registration_number = (row.get("REGISTRO_OPERADORA") or "").strip()
        legal_name = (row.get("RAZAO_SOCIAL") or "").strip()
        trade_name = (row.get("NOME_FANTASIA") or "").strip()
        if not registration_number.isdigit() or not (trade_name or legal_name):
            continue
        if registration_number in operators:
            raise OperatorDirectoryError(
                f"O registro ANS {registration_number} aparece mais de uma vez no arquivo oficial."
            )
        operators[registration_number] = trade_name or legal_name

    if not operators:
        raise OperatorDirectoryError("O arquivo oficial não contém operadoras válidas.")
    return operators
