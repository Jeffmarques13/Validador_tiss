from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import urljoin

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import AnsOperator, TissComponentVersion, TussTableMetadata, User
from app.db.session import get_db
from app.modules.audit_lgpd.service import record_audit_event
from app.modules.ans_updater.official_sources import (
    HistoryRow,
    is_official_url,
    parse_competence_page_links,
    parse_history_table,
)
from app.modules.ans_updater.operator_directory import (
    OperatorDirectoryError,
    parse_operator_directory,
)
from app.modules.auth.dependencies import get_client_ip, get_current_user, require_roles
from app.modules.tuss_catalog.service import TussCatalogError, load_latest_local_tuss_catalog
from app.modules.version_catalog.service import (
    SchemaPackageError,
    activate_version,
    extract_schema_sets,
    install_schema_set,
    rollback_version,
    upsert_history_rows,
)

router = APIRouter(prefix="/api/catalog", tags=["Catálogos TISS e TUSS"])

MAX_HISTORY_PAGE_BYTES = 5 * 1024 * 1024
MAX_OFFICIAL_PACKAGE_BYTES = 100 * 1024 * 1024
PORTUGUESE_MONTHS = (
    "janeiro",
    "fevereiro",
    "marco",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)


async def _fetch_official_bytes(url: str, *, max_bytes: int) -> bytes:
    if not is_official_url(url):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A URL não pertence a uma fonte oficial da ANS.")

    current_url = url
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            for _ in range(6):
                async with client.stream("GET", current_url) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            raise HTTPException(
                                status_code=status.HTTP_502_BAD_GATEWAY,
                                detail="A fonte oficial retornou um redirecionamento sem destino.",
                            )
                        current_url = urljoin(current_url, location)
                        if not is_official_url(current_url):
                            raise HTTPException(
                                status_code=status.HTTP_502_BAD_GATEWAY,
                                detail="A fonte oficial redirecionou para um domínio não autorizado.",
                            )
                        continue

                    response.raise_for_status()
                    content_length = response.headers.get("content-length")
                    if content_length and int(content_length) > max_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail="O arquivo da fonte oficial excede o limite permitido.",
                        )
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > max_bytes:
                            raise HTTPException(
                                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                detail="O arquivo da fonte oficial excede o limite permitido.",
                            )
                    return bytes(content)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Não foi possível obter o conteúdo da fonte oficial da ANS: {exc}",
        ) from exc

    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="A fonte oficial excedeu o limite de redirecionamentos.",
    )


async def _load_official_history() -> list[HistoryRow]:
    url = get_settings().ANS_TISS_HISTORY_URL
    html = await _fetch_official_bytes(url, max_bytes=MAX_HISTORY_PAGE_BYTES)
    try:
        return parse_history_table(html.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Não foi possível interpretar o histórico oficial da ANS: {exc}",
        ) from exc


def _competence_page_url(competence: str) -> str:
    year, month = competence.split("-")
    slug = PORTUGUESE_MONTHS[int(month) - 1]
    return f"{get_settings().ANS_TISS_PORTAL_URL.rstrip('/')}/padrao-tiss-{slug}-{year}"


@router.get("/xsd")
def get_xsd_catalog_status(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    versions = (
        db.query(TissComponentVersion)
        .order_by(
            TissComponentVersion.component.asc(),
            TissComponentVersion.version_code.desc(),
            TissComponentVersion.created_at.desc(),
        )
        .all()
    )
    archive_dir = get_settings().tuss_catalog_dir.parent / "official_downloads"
    local_packages = sorted(archive_dir.glob("comunicacao_*.zip"))
    return {
        "local_xsd_package_available": bool(local_packages),
        "versions": [
            {
                "id": version.id,
                "component": version.component,
                "version_code": version.version_code,
                "competence": version.competence,
                "status": version.status,
                "official_source_url": version.official_source_url,
                "sha256": version.sha256_hash,
                "compile_error": json.loads(version.notes or "{}").get("compile_error"),
            }
            for version in versions
        ],
    }


@router.get("/xsd/history")
async def get_xsd_history(
    _current_user: User = Depends(get_current_user),
) -> dict:
    rows = await _load_official_history()
    return {
        "official_source_url": get_settings().ANS_TISS_HISTORY_URL,
        "competences": [
            {
                "competence": row.competence,
                "competence_label": row.competence_label,
                "communication_versions": row.communication_versions,
            }
            for row in sorted(rows, key=lambda item: item.competence, reverse=True)
        ],
    }


@router.post("/xsd/history/{competence}/download")
async def download_historical_xsd_package(
    competence: str,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", competence):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Competência inválida.")

    history_rows = await _load_official_history()
    history_row = next((row for row in history_rows if row.competence == competence), None)
    if history_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="A competência solicitada não consta no histórico oficial da ANS.",
        )
    if not history_row.communication_versions:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="A competência não informa versões do componente de Comunicação.",
        )

    competence_url = _competence_page_url(competence)
    if not is_official_url(competence_url):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="A página da competência não é oficial.")
    page_bytes = await _fetch_official_bytes(competence_url, max_bytes=MAX_HISTORY_PAGE_BYTES)
    try:
        links = parse_competence_page_links(page_bytes.decode("utf-8", errors="replace"), competence_url)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Não foi possível interpretar a página oficial da competência: {exc}",
        ) from exc

    package_link = next(
        (link for link in links if link.component == "COMUNICACAO" and link.url.lower().endswith(".zip")),
        None,
    )
    if package_link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="O pacote ZIP de Comunicação não foi encontrado na página oficial desta competência.",
        )

    package_bytes = await _fetch_official_bytes(
        package_link.url,
        max_bytes=MAX_OFFICIAL_PACKAGE_BYTES,
    )
    try:
        schema_sets = extract_schema_sets(package_bytes)
    except SchemaPackageError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"O pacote oficial não contém schemas válidos: {exc}",
        ) from exc

    communication_sets = [item for item in schema_sets if item.component == "COMUNICACAO"]
    expected_versions = set(history_row.communication_versions)
    if not communication_sets or any(item.version_code not in expected_versions for item in communication_sets):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="As versões de Comunicação do pacote não correspondem ao histórico oficial desta competência.",
        )

    package_hash = hashlib.sha256(package_bytes).hexdigest()
    upsert_history_rows(db, history_rows, get_settings().ANS_TISS_HISTORY_URL)
    installed = [
        install_schema_set(
            db,
            schema_set,
            competence=competence,
            official_source_url=package_link.url,
            package_sha256=package_hash,
            status="STAGING",
        )
        for schema_set in schema_sets
    ]

    archive_dir = get_settings().tuss_catalog_dir.parent / "official_downloads"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / f"comunicacao_{competence.replace('-', '')}.zip"
    archive_path.write_bytes(package_bytes)

    record_audit_event(
        db,
        action="XSD_HISTORICAL_PACKAGE_DOWNLOADED",
        resource_type="TISS_SCHEMA_PACKAGE",
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "competence": competence,
            "source_url": package_link.url,
            "package_sha256": package_hash,
            "versions": [
                {"component": version.component, "version": version.version_code, "status": version.status}
                for version in installed
            ],
        },
        commit=False,
    )
    db.commit()
    return {
        "competence": competence,
        "source_url": package_link.url,
        "versions": [
            {
                "id": version.id,
                "component": version.component,
                "version_code": version.version_code,
                "status": version.status,
                "compile_error": json.loads(version.notes or "{}").get("compile_error"),
            }
            for version in installed
        ],
    }


@router.post("/xsd/import-local")
def import_latest_local_xsd_catalog(
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    archive_dir = get_settings().tuss_catalog_dir.parent / "official_downloads"
    packages = sorted(archive_dir.glob("comunicacao_*.zip"))
    if not packages:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nenhum pacote comunicacao_*.zip foi encontrado no catálogo local.",
        )
    archive_path = packages[-1]
    match = re.fullmatch(r"comunicacao_(\d{4})(\d{2})\.zip", archive_path.name)
    if not match:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Nome de pacote XSD não reconhecido: {archive_path.name}.",
        )

    package_bytes = archive_path.read_bytes()
    try:
        schema_sets = extract_schema_sets(package_bytes)
    except SchemaPackageError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    package_hash = hashlib.sha256(package_bytes).hexdigest()
    competence = f"{match.group(1)}-{match.group(2)}"
    source_url = get_settings().ANS_TISS_PORTAL_URL
    installed = [
        install_schema_set(
            db,
            schema_set,
            competence=competence,
            official_source_url=source_url,
            package_sha256=package_hash,
            status="STAGING",
        )
        for schema_set in schema_sets
    ]
    record_audit_event(
        db,
        action="XSD_CATALOG_IMPORTED",
        resource_type="TISS_SCHEMA_PACKAGE",
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "competence": competence,
            "package_sha256": package_hash,
            "versions": [
                {"component": version.component, "version": version.version_code, "status": version.status}
                for version in installed
            ],
        },
        commit=False,
    )
    db.commit()
    return {
        "competence": competence,
        "versions": [
            {
                "id": version.id,
                "component": version.component,
                "version_code": version.version_code,
                "status": version.status,
                "compile_error": json.loads(version.notes or "{}").get("compile_error"),
            }
            for version in installed
        ],
    }


@router.post("/xsd/{version_id}/activate")
def activate_xsd_catalog_version(
    version_id: str,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    version = db.query(TissComponentVersion).filter(TissComponentVersion.id == version_id).first()
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Versão XSD não encontrada.")
    try:
        activate_version(db, version, current_user.id)
    except SchemaPackageError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    record_audit_event(
        db,
        action="XSD_CATALOG_ACTIVATED",
        resource_type="TISS_SCHEMA_VERSION",
        resource_id=version.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={"component": version.component, "version": version.version_code},
        commit=False,
    )
    db.commit()
    return {"id": version.id, "component": version.component, "version_code": version.version_code, "status": version.status}


@router.post("/xsd/{version_id}/rollback")
def rollback_xsd_catalog_version(
    version_id: str,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    version = db.query(TissComponentVersion).filter(TissComponentVersion.id == version_id).first()
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Versão XSD não encontrada.")
    try:
        previous = rollback_version(db, version)
    except SchemaPackageError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    record_audit_event(
        db,
        action="XSD_CATALOG_ROLLED_BACK",
        resource_type="TISS_SCHEMA_VERSION",
        resource_id=version.id,
        user=current_user,
        ip_address=get_client_ip(request),
        details={"component": version.component, "version": version.version_code},
        commit=False,
    )
    db.commit()
    return {
        "rolled_back_version": version.version_code,
        "reactivated_version": previous.version_code if previous else None,
    }


@router.get("/tuss")
def get_tuss_catalog_status(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    active_tables = (
        db.query(TussTableMetadata)
        .filter(TussTableMetadata.is_active.is_(True))
        .order_by(TussTableMetadata.table_code.asc())
        .all()
    )
    latest_schema = (
        db.query(TissComponentVersion)
        .filter(TissComponentVersion.status == "ACTIVE")
        .order_by(TissComponentVersion.approved_at.desc())
        .first()
    )
    archive_dir = get_settings().tuss_catalog_dir.parent / "official_downloads"
    local_packages_available = any(archive_dir.glob("tuss_conceitos_*.zip"))
    return {
        "active_tuss_tables": [
            {
                "table_code": table.table_code,
                "table_name": table.table_name,
                "category": table.category,
                "competence": table.version_competence,
                "records_count": table.records_count,
                "downloaded_at": table.downloaded_at,
                "sha256": table.sha256_hash,
            }
            for table in active_tables
        ],
        "active_schema_version": latest_schema.version_code if latest_schema else None,
        "local_tuss_package_available": local_packages_available,
    }


@router.get("/operators")
def get_operator_directory_status(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    count = db.query(AnsOperator).count()
    latest = db.query(AnsOperator.updated_at).order_by(AnsOperator.updated_at.desc()).first()
    return {
        "count": count,
        "updated_at": latest[0] if latest else None,
        "official_source_url": get_settings().ANS_OPERATOR_DIRECTORY_URL,
    }


@router.post("/operators/refresh")
async def refresh_operator_directory(
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    source_url = get_settings().ANS_OPERATOR_DIRECTORY_URL
    content = await _fetch_official_bytes(source_url, max_bytes=10 * 1024 * 1024)
    try:
        operators = parse_operator_directory(content)
    except OperatorDirectoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Não foi possível importar o cadastro oficial de operadoras: {exc}",
        ) from exc

    now = datetime.now(timezone.utc)
    db.query(AnsOperator).delete(synchronize_session=False)
    db.add_all(
        [
            AnsOperator(
                registration_number=registration_number,
                display_name=display_name,
                updated_at=now,
            )
            for registration_number, display_name in operators.items()
        ]
    )
    record_audit_event(
        db,
        action="ANS_OPERATOR_DIRECTORY_REFRESHED",
        resource_type="ANS_OPERATOR_DIRECTORY",
        user=current_user,
        ip_address=get_client_ip(request),
        details={"records_count": len(operators), "source_url": source_url},
        commit=False,
    )
    db.commit()
    return {"count": len(operators), "updated_at": now, "official_source_url": source_url}


@router.post("/tuss/import-local")
def import_latest_local_tuss_catalog(
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    try:
        metadata_rows, imported_tables = load_latest_local_tuss_catalog(db)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except TussCatalogError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    record_audit_event(
        db,
        action="TUSS_CATALOG_IMPORTED" if imported_tables else "TUSS_CATALOG_REACTIVATED",
        resource_type="TUSS_TABLES",
        user=current_user,
        ip_address=get_client_ip(request),
        details={
            "tables": [
                {
                    "table_code": metadata.table_code,
                    "competence": metadata.version_competence,
                    "records_count": metadata.records_count,
                    "sha256": metadata.sha256_hash,
                }
                for metadata in metadata_rows
            ],
        },
        commit=False,
    )
    db.commit()
    return {
        "tables": [
            {
                "table_code": metadata.table_code,
                "table_name": metadata.table_name,
                "competence": metadata.version_competence,
                "records_count": metadata.records_count,
                "sha256": metadata.sha256_hash,
                "imported": metadata.table_code in imported_tables,
            }
            for metadata in metadata_rows
        ],
        "imported": bool(imported_tables),
    }


@router.post("/xsd/upload-zip")
async def upload_manual_xsd_zip(
    request: Request,
    file: UploadFile = File(...),
    competence: str = Query("manual", max_length=32),
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Allow ADMIN to stage an official ANS XSD .zip package (including legacy TISS 3.x) for testing and activation."""
    fname = (file.filename or "").lower()
    if not fname.endswith(".zip"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Envie um pacote oficial .zip contendo os arquivos .xsd do Padrão TISS.",
        )
    raw = await file.read(MAX_OFFICIAL_PACKAGE_BYTES + 1)
    if not raw or len(raw) > MAX_OFFICIAL_PACKAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Arquivo ZIP vazio ou excede o limite permitido.",
        )

    sha = hashlib.sha256(raw).hexdigest()
    try:
        sets = extract_schema_sets(raw)
    except SchemaPackageError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    staged = []
    for s in sets:
        row = install_schema_set(
            db,
            s,
            competence=competence.strip() or "manual",
            official_source_url=f"manual-upload://{file.filename}",
            package_sha256=sha,
            status="STAGING",
        )
        staged.append(
            {
                "id": row.id,
                "component": row.component,
                "version_code": row.version_code,
                "competence": row.competence,
                "status": row.status,
                "sha256": row.sha256_hash,
            }
        )

    record_audit_event(
        db,
        action="XSD_MANUAL_ZIP_STAGED",
        resource_type="TISS_SCHEMA",
        user=current_user,
        ip_address=get_client_ip(request),
        details={"filename": file.filename, "sha256": sha, "staged_count": len(staged)},
        commit=False,
    )
    db.commit()
    return {"staged": staged}
