from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from defusedxml import ElementTree as DefusedET
from defusedxml.common import DefusedXmlException, DTDForbidden, EntitiesForbidden, ExternalReferenceForbidden
from lxml import etree

DISALLOWED_BINARY_SIGNATURES = (
    (b"MZ", "Executável Windows (PE/EXE)"),
    (b"\x7fELF", "Binário ELF"),
    (b"%PDF-", "Documento PDF"),
    (b"\x89PNG", "Imagem PNG"),
    (b"\xff\xd8\xff", "Imagem JPEG"),
    (b"Rar!", "Arquivo RAR"),
    (b"7z\xbc\xaf'\x1c", "Arquivo 7-Zip"),
)

XML_ENCODING_RE = re.compile(
    rb'<\?xml[^>]+encoding\s*=\s*["\']([A-Za-z0-9._\-]+)["\']',
    re.IGNORECASE,
)
DOCTYPE_OR_ENTITY_RE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)
EXTERNAL_ENTITY_RE = re.compile(
    rb"<!\s*(DOCTYPE|ENTITY)[^>]+(SYSTEM|PUBLIC|file://|http://|https://|ftp://)",
    re.IGNORECASE,
)

MAX_XML_DEPTH = 50
MAX_XML_ELEMENTS = 400_000


class XmlSecurityViolationError(Exception):
    def __init__(self, code: str, message: str, normative_ref: str = "OWASP XXE / LGPD Art. 46"):
        super().__init__(message)
        self.code = code
        self.message = message
        self.normative_ref = normative_ref


class XmlMalformedError(Exception):
    def __init__(self, message: str, line: Optional[int] = None, column: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column


@dataclass
class ParsedXmlDocument:
    root: etree._Element
    tree: etree._ElementTree
    declared_encoding: str
    decoded_text: str
    raw_bytes: bytes
    element_count: int
    max_depth: int


def inspect_and_detect_encoding(raw_bytes: bytes) -> str:
    """Validate real file signature and return detected XML encoding."""
    if not raw_bytes or not raw_bytes.strip():
        raise XmlMalformedError("O arquivo enviado está vazio.")

    stripped_head = raw_bytes.lstrip()[:64]
    for magic, desc in DISALLOWED_BINARY_SIGNATURES:
        if raw_bytes.startswith(magic) or stripped_head.startswith(magic):
            raise XmlSecurityViolationError(
                "SEC-FILE-001",
                f"Tipo real do arquivo inválido: detectada assinatura de {desc} disfarçada de XML.",
            )

    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        declared = "UTF-16"
    elif raw_bytes.startswith(b"\xef\xbb\xbf"):
        declared = "UTF-8-SIG"
    else:
        if b"\x00" in raw_bytes[:4096]:
            raise XmlSecurityViolationError(
                "SEC-FILE-002",
                "Arquivo contém bytes nulos incompatíveis com texto XML codificado em UTF-8 ou ISO-8859-1.",
            )
        match = XML_ENCODING_RE.search(raw_bytes[:512])
        declared = match.group(1).decode("ascii", errors="replace").upper() if match else "UTF-8"

    if not stripped_head.startswith(b"<") and not raw_bytes.startswith(b"\xef\xbb\xbf<"):
        raise XmlMalformedError(
            "O arquivo não inicia com prólogo ou elemento raiz XML válido.",
            line=1,
            column=1,
        )

    return declared


def decode_xml_bytes(raw_bytes: bytes, declared_encoding: str) -> str:
    enc_candidates = [declared_encoding.lower()]
    if "iso-8859-1" not in enc_candidates and "latin1" not in enc_candidates:
        enc_candidates.extend(["utf-8", "iso-8859-1", "cp1252"])
    else:
        enc_candidates.extend(["cp1252", "utf-8"])

    for enc in enc_candidates:
        try:
            return raw_bytes.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def parse_xml_safely(raw_bytes: bytes, max_size_bytes: int = 50 * 1024 * 1024) -> ParsedXmlDocument:
    """
    Parse XML with multi-layered protection against XXE, SSRF, DTD loading,
    XML Billion Laughs, and excessive tree depth, preserving line numbers.
    """
    if len(raw_bytes) > max_size_bytes:
        raise XmlSecurityViolationError(
            "SEC-SIZE-001",
            f"Tamanho do XML ({len(raw_bytes)} bytes) excede o limite de segurança configurado ({max_size_bytes} bytes).",
        )

    declared_encoding = inspect_and_detect_encoding(raw_bytes)

    # Layer 1: Explicit raw inspection for external entities / DTD / Billion Laughs
    if EXTERNAL_ENTITY_RE.search(raw_bytes[:65536]):
        raise XmlSecurityViolationError(
            "SEC-XXE-001",
            "Bloqueado: tentativa de declaração de entidade externa (XXE / SYSTEM / PUBLIC) detectada no XML.",
        )

    if DOCTYPE_OR_ENTITY_RE.search(raw_bytes[:65536]):
        raise XmlSecurityViolationError(
            "SEC-DOS-001",
            "Bloqueado: declarações DTD/ENTITY não são permitidas em mensagens XML TISS (proteção anti-XXE e Billion Laughs).",
        )

    # Layer 2: defusedxml strict verification (forbids DTD, entities, and external references)
    try:
        DefusedET.fromstring(
            raw_bytes,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except (DTDForbidden, EntitiesForbidden, ExternalReferenceForbidden, DefusedXmlException) as exc:
        raise XmlSecurityViolationError(
            "SEC-XXE-002",
            f"Bloqueado pelo filtro de segurança XML (defusedxml): {exc}",
        ) from exc
    except DefusedET.ParseError:
        # Let lxml produce exact line and column diagnostics below
        pass

    # Layer 3: Hardened lxml parser (no network, no entity resolution, no DTD, no huge_tree)
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
        huge_tree=False,
        remove_comments=False,
        collect_ids=False,
    )

    try:
        root = etree.fromstring(raw_bytes, parser=parser)
    except etree.XMLSyntaxError as exc:
        line, col = (exc.position if exc.position else (exc.lineno, None))
        msg = str(exc)
        if "Excessive depth" in msg or "huge" in msg.lower():
            raise XmlSecurityViolationError(
                "SEC-DOS-002",
                f"Estrutura XML rejeitada por profundidade ou expansão excessiva: {msg}",
            ) from exc
        raise XmlMalformedError(msg, line=line, column=col) from exc

    # Layer 4: Iterative depth and element count inspection (no recursion stack overflow)
    element_count = 0
    max_depth = 0
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        if not isinstance(node.tag, str):
            continue
        element_count += 1
        if depth > max_depth:
            max_depth = depth
        if max_depth > MAX_XML_DEPTH:
            raise XmlSecurityViolationError(
                "SEC-DOS-003",
                f"Profundidade de aninhamento do XML ({max_depth}) excede o limite de segurança ({MAX_XML_DEPTH}).",
            )
        if element_count > MAX_XML_ELEMENTS:
            raise XmlSecurityViolationError(
                "SEC-DOS-004",
                f"Quantidade de elementos XML ({element_count}) excede o limite máximo permitido ({MAX_XML_ELEMENTS}).",
            )
        for child in node:
            stack.append((child, depth + 1))

    decoded_text = decode_xml_bytes(raw_bytes, declared_encoding)
    tree = etree.ElementTree(root)

    return ParsedXmlDocument(
        root=root,
        tree=tree,
        declared_encoding=declared_encoding,
        decoded_text=decoded_text,
        raw_bytes=raw_bytes,
        element_count=element_count,
        max_depth=max_depth,
    )
