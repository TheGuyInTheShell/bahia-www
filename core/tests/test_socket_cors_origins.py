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
