import base64
import hashlib

from cryptography.fernet import Fernet

from core.config.settings import settings


def _cipher() -> Fernet:
    secret = settings.API_KEY_ENC_SECRET
    if len(secret) < 32 or secret == "change_me_encryption_secret":
        raise ValueError("API_KEY_ENC_SECRET must be set to a private value of 32+ characters")
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return Fernet(key)


def encrypt_client_secret(secret: str) -> str:
    return _cipher().encrypt(secret.encode()).decode()


def decrypt_client_secret(ciphertext: str) -> str:
    return _cipher().decrypt(ciphertext.encode()).decode()
