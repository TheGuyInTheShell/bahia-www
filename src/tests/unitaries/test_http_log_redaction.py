import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config.settings import settings
from core.lib.debug import RequestTraceMiddleware
from core.security.guards.extension import FastAPI_Guard


def test_guard_detection_does_not_log_headers_or_query_values(caplog):
    app = FastAPI()
    FastAPI_Guard(app).extends()
    with caplog.at_level(logging.INFO):
        response = TestClient(app, client=("203.0.113.73", 50073)).get(
            "/blocked",
            params={"next": "https://example.test/private-state"},
            headers={
                "Authorization": "Bearer private-bearer",
                "Cookie": "access_token=private-cookie",
            },
        )

    assert response.status_code == 400
    assert "suspicious_activity" in caplog.text
    guard_messages = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name == "root" or record.name.startswith("guard_core")
    )
    for private in ("private-state", "private-bearer", "private-cookie"):
        assert private not in guard_messages


def test_request_trace_omits_query_values(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    app = FastAPI()
    app.add_middleware(RequestTraceMiddleware)
    TestClient(app).get(
        "/sign/in",
        params={"next": "/authorize?state=private-state", "token": "private-token"},
    )

    [message] = debug_messages
    assert '"path": "/sign/in"' in message
    assert "private-state" not in message
    assert "private-token" not in message


def test_uvicorn_access_log_omits_query_values(caplog):
    app = FastAPI()
    FastAPI_Guard(app).extends()
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d',
            "203.0.113.73:50073",
            "GET",
            "/sign/in?next=private-state&token=private-token",
            "1.1",
            200,
        )

    assert "/sign/in" in caplog.text
    assert "200" in caplog.text
    assert "private-state" not in caplog.text
    assert "private-token" not in caplog.text
