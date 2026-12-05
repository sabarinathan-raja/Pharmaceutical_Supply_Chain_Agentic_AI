
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.security_headers import (
    SecurityHeadersMiddleware,
)


def create_test_app():
    app = FastAPI()

    app.add_middleware(
        SecurityHeadersMiddleware
    )

    @app.get("/test")
    def test_endpoint():
        return {"status": "ok"}

    return app


def test_security_headers_are_present():
    client = TestClient(create_test_app())

    response = client.get("/test")

    assert response.status_code == 200

    assert (
        response.headers["X-Content-Type-Options"]
        == "nosniff"
    )

    assert (
        response.headers["X-Frame-Options"]
        == "DENY"
    )

    assert (
        response.headers["Referrer-Policy"]
        == "strict-origin-when-cross-origin"
    )

    assert (
        response.headers["Permissions-Policy"]
        == "camera=(), microphone=(), geolocation=()"
    )


def test_hsts_disabled_in_development(monkeypatch):
    monkeypatch.setenv(
        "APP_ENV",
        "development",
    )

    client = TestClient(create_test_app())
    response = client.get("/test")

    assert (
        "Strict-Transport-Security"
        not in response.headers
    )


def test_hsts_enabled_in_production(monkeypatch):
    monkeypatch.setenv(
        "APP_ENV",
        "production",
    )

    client = TestClient(create_test_app())
    response = client.get("/test")

    assert (
        response.headers["Strict-Transport-Security"]
        == "max-age=31536000; includeSubDomains"
    )
