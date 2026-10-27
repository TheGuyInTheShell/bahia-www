import re

from src.modules.auth.client_grants.crypto import (
    create_device_code,
    create_user_code,
    hash_secret,
    pkce_s256_challenge,
    verify_pkce_s256,
)


def test_pkce_s256_verifier_matches_only_its_challenge():
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

    assert pkce_s256_challenge(verifier) == challenge
    assert verify_pkce_s256(verifier, challenge)
    assert not verify_pkce_s256("wrong-verifier", challenge)


def test_device_and_user_codes_are_unpredictable_format_tokens():
    device_code = create_device_code()
    user_code = create_user_code()

    assert len(device_code) >= 40
    assert re.fullmatch(r"[A-HJ-NP-Z2-9]{8}", user_code)
    assert hash_secret(device_code) != device_code
    assert hash_secret(device_code) == hash_secret(device_code)
