import base64
import hashlib
import hmac
import re
import secrets


_PKCE_VERIFIER = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
_USER_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def create_device_code() -> str:
    return secrets.token_urlsafe(32)


def create_user_code() -> str:
    return "".join(secrets.choice(_USER_CODE_ALPHABET) for _ in range(8))


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def pkce_s256_challenge(verifier: str) -> str:
    if not _PKCE_VERIFIER.fullmatch(verifier):
        raise ValueError("Invalid PKCE verifier")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce_s256(verifier: str, challenge: str) -> bool:
    try:
        actual = pkce_s256_challenge(verifier)
    except (UnicodeEncodeError, ValueError):
        return False
    return hmac.compare_digest(actual, challenge)
