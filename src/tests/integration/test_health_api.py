import pytest
from fastapi.testclient import TestClient


def test_health_check_returns_healthy(client: TestClient):
    response = client.get("/api/v1/health/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "finance-frontiers-app"


def test_ping_returns_pong(client: TestClient):
    response = client.get("/api/v1/health/ping")
    assert response.status_code == 200
    data = response.json()
    assert data["ping"] == "pong"


def test_version_returns_version_info(client: TestClient):
    response = client.get("/api/v1/health/version")
    assert response.status_code == 200
    data = response.json()
    assert data["api_version"] == "v1"
    assert data["app_version"] == "0.1.0"


def test_basic_shield_endpoint(client: TestClient):
    response = client.get("/api/v1/health/test-basic-shield")
    assert response.status_code == 200
    data = response.json()
    assert data["api_version"] == "v1"


def test_health_returns_json_content_type(client: TestClient):
    response = client.get("/api/v1/health/")
    assert response.status_code == 200
    assert "application/json" in response.headers["content-type"]
