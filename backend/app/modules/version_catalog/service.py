from __future__ import annotations

import hashlib
import io
import json
import posixpath
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from lxml import etree
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import TissCompetence, TissComponentVersion

ROOT_XSD_PATTERNS = [
    # (component, regex over basename) -> version groups
    ("MONITORAMENTO", re.compile(r"^tissMonitoramentoV(\d+)_(\d{2})_(\d{2})\.xsd$", re.IGNORECASE)),
    ("COMUNICACAO", re.compile(r"^tissV(\d+)_(\d{2})_(\d{2})\.xsd$", re.IGNORECASE)),
]
ALLOWED_SCHEMA_EXTENSIONS = (".xsd", ".wsdl")
MAX_SCHEMA_FILE_BYTES = 5 * 1024 * 1024


class SchemaPackageError(Exception):
    pass


@dataclass
class DetectedSchemaSet:
    component: str
    version_code: str
    root_xsd_filename: str
    files: Dict[str, bytes] = field(default_factory=dict)
    folder_label: str = ""

    @property
    def manifest_sha256(self) -> str:
        h = hashlib.sha256()
        for name in sorted(self.files):
            h.update(name.encode("utf-8"))
            h.update(hashlib.sha256(self.files[name]).digest())
        return h.hexdigest()


def _decode_zip_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if not (info.flag_bits & 0x800):
        try:
            name = name.encode("cp437").decode("cp850")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return name.replace("\\", "/")


def extract_schema_sets(zip_bytes: bytes, *, _depth: int = 0) -> List[DetectedSchemaSet]:
    """Read an official ANS Componente de Comunicação ZIP (including nested version ZIPs) and group XSD/WSDL."""
    if _depth > 2:
        raise SchemaPackageError("Profundidade excessiva de arquivos ZIP aninhados.")
    if not zip_bytes.startswith(b"PK"):
        raise SchemaPackageError("O pacote informado não é um arquivo ZIP válido.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise SchemaPackageError(f"ZIP corrompido: {exc}") from exc

    folders: Dict[str, Dict[str, bytes]] = {}
    nested_sets: List[DetectedSchemaSet] = []
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = _decode_zip_name(info)
            norm = posixpath.normpath(name)
            if norm.startswith("..") or norm.startswith("/") or ":" in norm or "\x00" in norm:
                raise SchemaPackageError(f"Caminho inseguro no pacote: {name}")
            base = posixpath.basename(norm)
            if base.lower().endswith(".zip"):
                if info.file_size > 20 * 1024 * 1024:
                    raise SchemaPackageError(f"ZIP interno excessivamente grande: {base}")
                inner_bytes = zf.read(info)
                try:
                    nested_sets.extend(extract_schema_sets(inner_bytes, _depth=_depth + 1))
                except SchemaPackageError:
                    continue
                continue
            if not base.lower().endswith(ALLOWED_SCHEMA_EXTENSIONS):
                continue
            if info.file_size > MAX_SCHEMA_FILE_BYTES:
                raise SchemaPackageError(f"Arquivo de schema excessivamente grande: {base}")
            folder = posixpath.dirname(norm)
            folders.setdefault(folder, {})[base] = zf.read(info)

    sets: List[DetectedSchemaSet] = list(nested_sets)
    for folder, files in folders.items():
        for component, pattern in ROOT_XSD_PATTERNS:
            roots = [n for n in files if pattern.match(n)]
            if not roots:
                continue
            m = pattern.match(roots[0])
            assert m is not None
            version = f"{int(m.group(1)):02d}.{m.group(2)}.{m.group(3)}"
            sets.append(
                DetectedSchemaSet(
                    component=component,
                    version_code=version,
                    root_xsd_filename=roots[0],
                    files=dict(files),
                    folder_label=folder,
                )
            )
            break
    if not sets:
        raise SchemaPackageError(
            "Nenhum schema raiz TISS (tissVx_xx_xx.xsd ou tissMonitoramentoVx_xx_xx.xsd) encontrado no pacote."
        )
    return sets


def _trusted_schema_parser() -> etree.XMLParser:
    # Official ANS schema files only (never user uploads). The W3C xmldsig-core-schema.xsd
    # bundled by ANS declares internal entities, so internal entity expansion is allowed here,
    # while network access and external DTD loading remain disabled.
    return etree.XMLParser(no_network=True, load_dtd=False, resolve_entities=True, huge_tree=False)


def compile_schema(root_xsd_path: Path) -> etree.XMLSchema:
    doc = etree.parse(str(root_xsd_path), parser=_trusted_schema_parser())
    return etree.XMLSchema(doc)


def install_schema_set(
    db: Session,
    schema_set: DetectedSchemaSet,
    *,
    competence: str,
    official_source_url: str,
    package_sha256: str,
    status: str = "STAGING",
) -> TissComponentVersion:
    """Persist files under catalog_data/schemas/<COMPONENT>/<VERSION>/<manifest12>/ and compile-test them."""
    settings = get_settings()
    manifest = schema_set.manifest_sha256

    existing = (
        db.query(TissComponentVersion)
        .filter(
            TissComponentVersion.component == schema_set.component,
            TissComponentVersion.version_code == schema_set.version_code,
            TissComponentVersion.sha256_hash == manifest,
        )
        .first()
    )
    if existing:
        return existing

    target = settings.schemas_catalog_dir / schema_set.component / schema_set.version_code / manifest[:12]
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    for name, content in schema_set.files.items():
        (target / name).write_bytes(content)

    compile_error: Optional[str] = None
    try:
        compile_schema(target / schema_set.root_xsd_filename)
    except (etree.XMLSchemaParseError, etree.XMLSyntaxError) as exc:
        compile_error = str(exc)

    effective = _lookup_effective_dates(db, competence)
    row = TissComponentVersion(
        component=schema_set.component,
        version_code=schema_set.version_code,
        competence=competence,
        namespace_uri="http://www.ans.gov.br/padroes/tiss/schemas",
        root_xsd_filename=schema_set.root_xsd_filename,
        schema_directory=str(target),
        published_date=effective.get("published"),
        effective_start_date=effective.get("effective"),
        implementation_deadline=effective.get("deadline"),
        official_source_url=official_source_url,
        sha256_hash=manifest,
        status="FAILED_COMPILATION" if compile_error else status,
        notes=json.dumps(
            {
                "package_sha256": package_sha256,
                "official_folder": schema_set.folder_label,
                "files": sorted(schema_set.files),
                "compile_error": compile_error,
            },
            ensure_ascii=False,
        ),
    )
    db.add(row)
    db.flush()
    return row


def _lookup_effective_dates(db: Session, competence: str) -> Dict[str, Optional[date]]:
    row = db.query(TissCompetence).filter(TissCompetence.competence == competence).first()
    if not row:
        return {}
    return {
        "published": row.published_date,
        "effective": row.effective_start_date,
        "deadline": row.implementation_deadline,
    }


def activate_version(db: Session, version: TissComponentVersion, approver_id: Optional[str]) -> None:
    """Activate a version; a previously ACTIVE package for the same component+version becomes SUPERSEDED."""
    if version.status == "FAILED_COMPILATION":
        raise SchemaPackageError("Não é possível ativar um schema que falhou no teste de compilação.")
    for other in (
        db.query(TissComponentVersion)
        .filter(
            TissComponentVersion.component == version.component,
            TissComponentVersion.version_code == version.version_code,
            TissComponentVersion.status == "ACTIVE",
            TissComponentVersion.id != version.id,
        )
        .all()
    ):
        other.status = "SUPERSEDED"
    version.status = "ACTIVE"
    version.approved_by_id = approver_id
    version.approved_at = datetime.now(timezone.utc)


def rollback_version(db: Session, version: TissComponentVersion) -> Optional[TissComponentVersion]:
    """Deactivate an ACTIVE version and reactivate the most recent SUPERSEDED package of the same version."""
    if version.status != "ACTIVE":
        raise SchemaPackageError("Apenas versões ativas podem sofrer rollback.")
    version.status = "ROLLED_BACK"
    previous = (
        db.query(TissComponentVersion)
        .filter(
            TissComponentVersion.component == version.component,
            TissComponentVersion.version_code == version.version_code,
            TissComponentVersion.status == "SUPERSEDED",
        )
        .order_by(TissComponentVersion.approved_at.desc())
        .first()
    )
    if previous:
        previous.status = "ACTIVE"
    return previous


def resolve_active_schema(
    db: Optional[Session], component: str, version_code: Optional[str]
) -> Optional[TissComponentVersion]:
    if db is None or not version_code:
        return None
    return (
        db.query(TissComponentVersion)
        .filter(
            TissComponentVersion.component == component,
            TissComponentVersion.version_code == version_code,
            TissComponentVersion.status == "ACTIVE",
        )
        .order_by(TissComponentVersion.approved_at.desc())
        .first()
    )


def competence_in_force(db: Optional[Session], reference: Optional[date]) -> Optional[TissCompetence]:
    if db is None:
        return None
    q = db.query(TissCompetence)
    if reference:
        q = q.filter(TissCompetence.effective_start_date <= reference)
    return q.order_by(TissCompetence.effective_start_date.desc()).first()


def upsert_history_rows(db: Session, rows, source_url: str) -> int:
    """Insert or update competences parsed from the official history table. Returns new rows count."""
    created = 0
    for r in rows:
        row = db.query(TissCompetence).filter(TissCompetence.competence == r.competence).first()
        if row is None:
            row = TissCompetence(competence=r.competence, competence_label=r.competence_label, official_source_url=source_url)
            db.add(row)
            created += 1
        row.competence_label = r.competence_label
        row.published_date = r.published_date
        row.effective_start_date = r.effective_start_date
        row.implementation_deadline = r.implementation_deadline
        row.organizational_version = r.organizational_version
        row.content_structure_version = r.content_structure_version
        row.health_concepts_version = r.health_concepts_version
        row.security_privacy_version = r.security_privacy_version
        row.communication_versions_json = r.communication_versions_json()
        row.official_source_url = source_url
        row.retrieved_at = datetime.now(timezone.utc)
    db.flush()
    return created
