from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.db.session import Base, SessionLocal, engine
from app.modules.adjustments.router import router as adjustments_router
from app.modules.audit_lgpd.router import router as audit_lgpd_router
from app.modules.auth.router import bootstrap_initial_data, router as auth_router
from app.modules.catalog.custom_codes import router as custom_codes_router
from app.modules.catalog.router import router as catalog_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.importer.router import router as importer_router
from app.modules.reports.router import router as reports_router
from app.modules.validator_engine.business_rules import validate_complementary_business_rules
from app.modules.validator_engine.calc_validator import validate_financial_calculations
from app.modules.validator_engine.orchestrator import register_validator_step
from app.modules.validator_engine.xsd_validator import validate_against_active_xsd
from app.modules.validator_engine.tuss_validator import validate_tuss_terms

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    register_validator_step(validate_against_active_xsd)
    register_validator_step(validate_tuss_terms)
    register_validator_step(validate_financial_calculations)
    register_validator_step(validate_complementary_business_rules)
    db = SessionLocal()
    try:
        bootstrap_initial_data(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Plataforma corporativa para validação estrutural (XSD), terminológica (TUSS), "
        "financeira e normativa de arquivos XML no Padrão TISS da ANS."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next) -> Response:
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    return response


@app.get("/api/health", tags=["Infraestrutura"])
def health_check():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
    }


app.include_router(auth_router)
app.include_router(dashboard_router)
app.include_router(importer_router)
app.include_router(catalog_router)
app.include_router(custom_codes_router)
app.include_router(reports_router)
app.include_router(audit_lgpd_router)
app.include_router(adjustments_router)
