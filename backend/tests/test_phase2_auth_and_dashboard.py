from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.security import decrypt_bytes_at_rest, encrypt_bytes_at_rest


def test_health_and_security_headers(client: TestClient):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert "no-store" in res.headers["Cache-Control"]


def test_aes256_gcm_vault_roundtrip():
    sample_xml = b'<?xml version="1.0" encoding="UTF-8"?><ans:mensagemTISS/>'
    encrypted = encrypt_bytes_at_rest(sample_xml)
    assert encrypted != sample_xml
    assert b"mensagemTISS" not in encrypted
    decrypted = decrypt_bytes_at_rest(encrypted)
    assert decrypted == sample_xml


def test_login_rbac_and_session_revocation(client: TestClient):
    # Unauthenticated blocked
    unauth = client.get("/api/dashboard/summary")
    assert unauth.status_code == 401

    # Valid admin login
    login_res = client.post(
        "/api/auth/login",
        json={"email": "admin@hospital.local", "password": "Admin@Tiss2026!Seguro"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Reject password outside 6-8 numeric digits
    bad_pwd = client.post(
        "/api/auth/users",
        headers=headers,
        json={
            "email": "invalido@hospital.local",
            "full_name": "Teste Invalido",
            "password": "12345",
            "role": "FATURISTA",
        },
    )
    assert bad_pwd.status_code == 422

    # Create FATURISTA user with 6-8 digit numeric password
    create_res = client.post(
        "/api/auth/users",
        headers=headers,
        json={
            "email": "faturista@hospital.local",
            "full_name": "Analista de Faturamento",
            "password": "202612",
            "role": "FATURISTA",
        },
    )
    assert create_res.status_code == 201

    # Login as FATURISTA and verify RBAC blocks user management
    fat_login = client.post(
        "/api/auth/login",
        json={"email": "faturista@hospital.local", "password": "202612"},
    )
    assert fat_login.status_code == 200
    fat_headers = {"Authorization": f"Bearer {fat_login.json()['access_token']}"}
    forbidden_res = client.get("/api/auth/users", headers=fat_headers)
    assert forbidden_res.status_code == 403

    # Logout revokes session immediately
    logout_res = client.post("/api/auth/logout", headers=fat_headers)
    assert logout_res.status_code == 200
    after_logout = client.get("/api/auth/me", headers=fat_headers)
    assert after_logout.status_code == 401


def test_dashboard_returns_real_zeroed_metrics_on_clean_database(
    client: TestClient, admin_headers: dict[str, str]
):
    dash = client.get("/api/dashboard/summary", headers=admin_headers)
    assert dash.status_code == 200
    body = dash.json()
    assert body["total_xml_analyzed"] == 0
    assert body["xml_approved"] == 0
    assert body["xml_with_warnings"] == 0
    assert body["xml_with_errors"] == 0
    assert body["conformity_percentage"] == 0.0
    assert body["total_guides_analyzed"] == 0
    assert body["recent_validations"] == []
