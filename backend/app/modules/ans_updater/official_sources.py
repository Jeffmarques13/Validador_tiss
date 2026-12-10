"""
Parsers for the OFFICIAL ANS publication pages (gov.br/ans).

Investigation result (Fase 1/4): the ANS does not publish a REST API, RSS feed or
machine-readable metadata for the TISS standard. The normative sources are:

1. Página "Padrão TISS - Histórico das versões dos Componentes do Padrão TISS":
   HTML table with competência, publicação, início de vigência, limite de
   implantação and the version of each of the five components.
2. Página da competência vigente (ex.: ".../padrao-tiss-novembro-2026"), linked from
   the main TISS page, with the official ZIP packages of each component.
3. TUSS: Componente de Representação de Conceitos em Saúde (ZIP com planilhas XLSX)
   and the official ANS terminology service (OCL) referenced on the "Códigos da TUSS" page.

Only domains under gov.br / ans.gov.br are accepted as normative sources.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

OFFICIAL_HOST_SUFFIXES = ("gov.br", "ans.gov.br")

MONTHS_PT = {
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
}

VERSION_RE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{2})\b")
DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
COMPETENCE_RE = re.compile(r"\b([A-Za-zç]{3})/(\d{4})\b")


def is_official_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and any(
        host == suffix or host.endswith("." + suffix) for suffix in OFFICIAL_HOST_SUFFIXES
    )


def parse_competence_label(label: str) -> Optional[str]:
    """'nov/2026' -> '2026-11'."""
    m = COMPETENCE_RE.search(label.strip())
    if not m:
        return None
    month = MONTHS_PT.get(m.group(1).lower()[:3])
    if not month:
        return None
    return f"{int(m.group(2)):04d}-{month:02d}"


def parse_br_date(text: str) -> Optional[date]:
    m = DATE_RE.search(text or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


@dataclass
class HistoryRow:
    competence: str
    competence_label: str
    published_date: Optional[date]
    effective_start_date: Optional[date]
    implementation_deadline: Optional[date]
    organizational_version: Optional[str]
    content_structure_version: Optional[str]
    health_concepts_version: Optional[str]
    security_privacy_version: Optional[str]
    communication_versions: List[str] = field(default_factory=list)

    def communication_versions_json(self) -> str:
        return json.dumps(self.communication_versions)


def parse_history_table(html: str) -> List[HistoryRow]:
    """Parse the official history table. Raises ValueError if the layout changed."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        raise ValueError("Tabela de histórico de versões não encontrada na página oficial da ANS.")

    header_cells = [" ".join(th.get_text(" ").split()).lower() for th in table.find_all("th")]
    expected = ["competência", "publicação", "início de vigência", "limite de implantação", "comunicação"]
    if header_cells and not all(any(exp in h for h in header_cells) for exp in expected):
        raise ValueError(
            "O layout da tabela oficial de histórico mudou (cabeçalhos inesperados). "
            "Revisão manual necessária antes de importar."
        )

    rows: List[HistoryRow] = []
    for tr in table.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 9:
            continue
        texts = [" ".join(td.get_text(" ").split()) for td in tds]
        competence = parse_competence_label(texts[0])
        if not competence:
            continue
        comm_versions = [
            f"{a}.{b}.{c}" for a, b, c in VERSION_RE.findall(texts[8])
        ]
        rows.append(
            HistoryRow(
                competence=competence,
                competence_label=texts[0].strip(),
                published_date=parse_br_date(texts[1]),
                effective_start_date=parse_br_date(texts[2]),
                implementation_deadline=parse_br_date(texts[3]),
                organizational_version=texts[4] or None,
                content_structure_version=texts[5] or None,
                health_concepts_version=texts[6] or None,
                security_privacy_version=texts[7] or None,
                communication_versions=comm_versions,
            )
        )
    if not rows:
        raise ValueError("Nenhuma competência reconhecida na tabela oficial de histórico.")
    return rows


COMPONENT_LINK_PATTERNS: Dict[str, List[str]] = {
    "ORGANIZACIONAL": ["componente organizacional", "componente-organizacional"],
    "CONTEUDO_ESTRUTURA": ["conteúdo e estrutura", "conteudoeestrutura", "contedoeestrutura"],
    "REPRESENTACAO_CONCEITOS": ["representação de conceitos", "representacao_de_conceitos"],
    "SEGURANCA": ["segurança e privacidade", "segurana", "seguranca"],
    "COMUNICACAO": ["componente de comunicação", "comunicao_", "comunicacao_"],
    "ARQUIVOS_AUXILIARES": ["arquivos auxiliares", "arquivos_auxiliares"],
}


@dataclass
class ComponentLink:
    component: str
    url: str
    label: str
    package_competence: Optional[str]


def find_current_competence_page_url(main_page_html: str, base_url: str) -> Optional[str]:
    soup = BeautifulSoup(main_page_html, "html.parser")
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"].strip())
        if re.search(r"/padrao-tiss-[a-z]+-\d{4}$", href) and is_official_url(href):
            return href
    return None


def parse_competence_page_links(html: str, base_url: str) -> List[ComponentLink]:
    soup = BeautifulSoup(html, "html.parser")
    found: List[ComponentLink] = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"].strip())
        if not is_official_url(href):
            continue
        label = " ".join(a.get_text(" ").split())
        hay = f"{label} {href}".lower()
        for component, patterns in COMPONENT_LINK_PATTERNS.items():
            if any(p in hay for p in patterns) and (href.lower().endswith((".zip", ".pdf"))):
                if href in seen:
                    continue
                seen.add(href)
                m = re.search(r"_(\d{4})(\d{2})\.(zip|pdf)$", href)
                pkg_comp = f"{m.group(1)}-{m.group(2)}" if m else None
                found.append(ComponentLink(component, href, label, pkg_comp))
                break
    return found
