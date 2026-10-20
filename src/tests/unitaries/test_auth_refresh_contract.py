from pathlib import Path


ROOT = Path(__file__).parents[3]

def test_refresh_cookie_travels_on_page_navigation():
    """El cookie refresh_token usa path="/": debe viajar también con las
    navegaciones de página (server-rendered) para que SessionRefreshMiddleware
    (src/addons/session/) pueda recuperar la sesión cuando el access token
    expiró — en vez de hacer sign-out al cambiar de vista."""
    auth_controller = (ROOT / "src/api/auth/controller.py").read_text(encoding="utf-8")
    sign_partial = (ROOT / "src/app/partials/sign/partial.py").read_text(encoding="utf-8")

    for source in (auth_controller, sign_partial):
        assert 'path="/"' in source
        assert 'path=f"{self.prefix}/auth/refresh"' not in source
        assert 'path=f"{self.Apis.prefix}/auth/refresh"' not in source
