import pytest
from pydantic import ValidationError

from src.modules.auth.confidential_clients.schemas import OAuthClientProfile
from src.modules.auth.oauth_clients import safe_oauth_redirect_uri


def test_extension_managed_notebooklm_has_no_native_oauth_profile():
    with pytest.raises(ValidationError):
        OAuthClientProfile.model_validate({
            "provider": "notebooklm",
            "name": "NotebookLM",
            "client_id": "notebooklm",
            "redirect_uris": ["https://notebook.google.com/callback"],
            "token_endpoint_auth_method": "client_secret_basic",
        })


@pytest.mark.parametrize("uri", [
    "https://notebook.google.com/*",
    "http://notebook.google.com/oauth/callback",
    "https://notebook.google.com/oauth/callback#fragment",
])
def test_notebooklm_does_not_relax_redirect_validation(uri):
    assert not safe_oauth_redirect_uri(uri)
