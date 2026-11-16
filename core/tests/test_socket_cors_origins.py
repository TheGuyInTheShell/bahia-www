from core.config.settings import settings


def test_socket_origins_include_configured_extension_origins(monkeypatch):
    monkeypatch.setattr(settings, "URL", "https://api.example.test")
    monkeypatch.setattr(
        settings,
        "AUTH_EXTENSION_ORIGINS",
        " chrome-extension://extension-one, ,chrome-extension://extension-two ",
    )

    assert settings.socket_allowed_origins() == [
        "https://api.example.test",
        "chrome-extension://extension-one",
        "chrome-extension://extension-two",
    ]


def test_socket_origin_allowed_accepts_a_local_panel_on_another_port(monkeypatch):
    monkeypatch.setattr(settings, "URL", "http://localhost:8000")
    monkeypatch.setattr(
        settings,
        "AUTH_EXTENSION_ORIGINS",
        "chrome-extension://extension-one",
    )

    assert settings.socket_origin_allowed("http://localhost:8001") is True
    assert settings.socket_origin_allowed("http://127.0.0.1:8001") is True
    assert settings.socket_origin_allowed("chrome-extension://extension-one") is True


def test_socket_origin_allowed_rejects_unknown_origins_in_public_deployments(
    monkeypatch,
):
    monkeypatch.setattr(settings, "URL", "https://api.example.test")
    monkeypatch.setattr(settings, "AUTH_EXTENSION_ORIGINS", "")

    assert settings.socket_origin_allowed("https://api.example.test") is True
    assert settings.socket_origin_allowed("http://localhost:8001") is False
    assert settings.socket_origin_allowed("https://evil.example.test") is False
    assert settings.socket_origin_allowed(None) is False


def test_engineio_accepts_the_local_panel_origin(monkeypatch):
    from engineio.async_server import AsyncServer

    monkeypatch.setattr(settings, "URL", "http://localhost:8000")
    server = AsyncServer(cors_allowed_origins=settings.socket_origin_allowed)

    assert server._cors_allowed_origins(
        {"HTTP_ORIGIN": "http://localhost:8001"}
    ) == ["http://localhost:8001"]
