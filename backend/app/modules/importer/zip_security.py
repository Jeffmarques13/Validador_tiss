from __future__ import annotations

import io
import os
import posixpath
import zipfile
from dataclasses import dataclass
from pathlib import PurePath
from typing import List

DISALLOWED_ARCHIVE_EXTENSIONS = {
    ".exe", ".dll", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jar", ".msi", ".scr", ".com", ".sh", ".py", ".php"
}
MAX_COMPRESSION_RATIO = 100.0


class ZipSecurityError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ExtractedXmlEntry:
    filename: str
    raw_bytes: bytes


def extract_xml_files_from_zip(
    zip_bytes: bytes,
    *,
    max_files: int = 100,
    max_total_uncompressed_bytes: int = 150 * 1024 * 1024,
    max_single_file_bytes: int = 50 * 1024 * 1024,
) -> List[ExtractedXmlEntry]:
    """
    Safely extract XML files in-memory from a ZIP archive with protection against:
    - ZipSlip / Path Traversal (../, drive letters, absolute paths, symlinks)
    - Zip Bomb (compression ratio and cumulative uncompressed size)
    - Malicious executable payloads inside archives
    """
    if not zip_bytes.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        raise ZipSecurityError("SEC-ZIP-001", "Assinatura real do arquivo não corresponde a um pacote ZIP válido.")

    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ZipSecurityError("SEC-ZIP-002", f"Arquivo ZIP corrompido ou malformado: {exc}") from exc

    with zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        if not infos:
            raise ZipSecurityError("SEC-ZIP-003", "O arquivo ZIP enviado não contém arquivos.")
        if len(infos) > max_files:
            raise ZipSecurityError(
                "SEC-ZIP-004",
                f"Quantidade de arquivos no ZIP ({len(infos)}) excede o limite permitido ({max_files}).",
            )

        extracted: List[ExtractedXmlEntry] = []
        cumulative_bytes = 0

        for info in infos:
            raw_name = info.filename.replace("\\", "/")
            norm_path = posixpath.normpath(raw_name)

            # Anti-ZipSlip / Path Traversal checks
            if (
                raw_name.startswith(("/", "\\"))
                or norm_path.startswith("..")
                or "/../" in f"/{raw_name}/"
                or ":" in raw_name
                or "\x00" in raw_name
            ):
                raise ZipSecurityError(
                    "SEC-ZIP-005",
                    f"Bloqueado: tentativa de Path Traversal detectada no item '{info.filename}'.",
                )

            # Symlink check (Unix external_attr S_IFLNK = 0o120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise ZipSecurityError(
                    "SEC-ZIP-006",
                    f"Bloqueado: link simbólico não permitido dentro do pacote ZIP ('{info.filename}').",
                )

            base_name = PurePath(norm_path).name
            ext = os.path.splitext(base_name)[1].lower()
            if ext in DISALLOWED_ARCHIVE_EXTENSIONS:
                raise ZipSecurityError(
                    "SEC-ZIP-007",
                    f"Bloqueado: arquivo potencialmente executável/malicioso detectado no ZIP ('{base_name}').",
                )

            if ext != ".xml":
                continue

            # Anti-ZipBomb inspection
            if info.file_size > max_single_file_bytes:
                raise ZipSecurityError(
                    "SEC-ZIP-008",
                    f"O arquivo '{base_name}' ({info.file_size} bytes) excede o tamanho máximo por XML.",
                )

            if info.compress_size > 0:
                ratio = info.file_size / info.compress_size
                if ratio > MAX_COMPRESSION_RATIO and info.file_size > 2 * 1024 * 1024:
                    raise ZipSecurityError(
                        "SEC-ZIP-009",
                        f"Bloqueado: razão de compressão suspeita ({ratio:.1f}x) em '{base_name}' (proteção anti-ZipBomb).",
                    )

            cumulative_bytes += info.file_size
            if cumulative_bytes > max_total_uncompressed_bytes:
                raise ZipSecurityError(
                    "SEC-ZIP-010",
                    "Tamanho total descompactado do pacote ZIP excede o limite de segurança.",
                )

            # Stream read bounded strictly to max_single_file_bytes + 1
            with zf.open(info, "r") as fp:
                chunk = fp.read(max_single_file_bytes + 1)
                if len(chunk) > max_single_file_bytes:
                    raise ZipSecurityError(
                        "SEC-ZIP-011",
                        f"Tamanho real extraído de '{base_name}' divergiu do cabeçalho e excedeu o limite.",
                    )

            extracted.append(ExtractedXmlEntry(filename=base_name, raw_bytes=chunk))

        if not extracted:
            raise ZipSecurityError("SEC-ZIP-012", "Nenhum arquivo com extensão .xml foi encontrado dentro do ZIP.")

        return extracted
