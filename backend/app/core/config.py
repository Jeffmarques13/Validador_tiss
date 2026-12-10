from __future__ import annotations

import base64
import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent
STORAGE_DIR = BACKEND_DIR / "storage"
CATALOG_DIR = BACKEND_DIR / "catalog_data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    APP_NAME: str = "Validador XML TISS - ANS"
    APP_VERSION: str = "1.0.0"

    DATABASE_URL: str = f"sqlite:///{(STORAGE_DIR / 'validador_tiss.db').as_posix()}"

    JWT_SECRET_KEY: str = "dev-local-tiss-validator-secret-key-change-in-production-64bytes"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120

    FILE_ENCRYPTION_KEY: str = ""

    INITIAL_ADMIN_EMAIL: str = "admin@hospital.local"
    INITIAL_ADMIN_PASSWORD: str = "Admin@Tiss2026!Seguro"
    INITIAL_ADMIN_NAME: str = "Administrador TISS"

    MAX_UPLOAD_FILE_SIZE_MB: int = 50
    MAX_ZIP_EXTRACTED_SIZE_MB: int = 150
    MAX_ZIP_FILES_COUNT: int = 100
    DEFAULT_RETENTION_DAYS: int = 30
    ZERO_STORAGE_MODE: bool = False

    ANS_TISS_PORTAL_URL: str = (
        "https://www.gov.br/ans/pt-br/assuntos/prestadores/"
        "padrao-para-troca-de-informacao-de-saude-suplementar-2013-tiss"
    )
    ANS_TISS_HISTORY_URL: str = (
        "https://www.gov.br/ans/pt-br/assuntos/prestadores/"
        "padrao-para-troca-de-informacao-de-saude-suplementar-2013-tiss/"
        "padrao-tiss-historico-das-versoes-dos-componentes-do-padrao-tiss"
    )
    ANS_TUSS_PORTAL_URL: str = (
        "https://www.gov.br/ans/pt-br/assuntos/prestadores/"
        "tuss-tabelas-unificadas-da-saude-suplementar"
    )
    ANS_OPEN_DATA_FTP_URL: str = "https://dadosabertos.ans.gov.br/FTP/PDA/"
    ANS_OPERATOR_DIRECTORY_URL: str = (
        "https://dadosabertos.ans.gov.br/FTP/PDA/"
        "operadoras_de_plano_de_saude_ativas/Relatorio_cadop.csv"
    )

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def normalized_database_url(self) -> str:
        url = self.DATABASE_URL.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        return url

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def encrypted_uploads_dir(self) -> Path:
        path = STORAGE_DIR / "encrypted_uploads"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def ans_staging_dir(self) -> Path:
        path = STORAGE_DIR / "ans_staging"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def exports_dir(self) -> Path:
        path = STORAGE_DIR / "exports"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def schemas_catalog_dir(self) -> Path:
        path = CATALOG_DIR / "schemas"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def tuss_catalog_dir(self) -> Path:
        path = CATALOG_DIR / "tuss"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def get_aes_key(self) -> bytes:
        """Return 32-byte key for AES-256-GCM encryption at rest."""
        if self.FILE_ENCRYPTION_KEY:
            raw = base64.urlsafe_b64decode(self.FILE_ENCRYPTION_KEY.encode("utf-8"))
            if len(raw) != 32:
                raise ValueError("FILE_ENCRYPTION_KEY must decode to 32 bytes (AES-256).")
            return raw

        if self.APP_ENV == "production":
            raise RuntimeError("FILE_ENCRYPTION_KEY is mandatory in production.")

        STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        key_file = STORAGE_DIR / ".local_vault_key"
        if key_file.exists():
            return base64.urlsafe_b64decode(key_file.read_bytes().strip())

        generated = secrets.token_bytes(32)
        encoded = base64.urlsafe_b64encode(generated)
        key_file.write_bytes(encoded)
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        return generated


@lru_cache
def get_settings() -> Settings:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    CATALOG_DIR.mkdir(parents=True, exist_ok=True)
    return Settings()
