from urllib.parse import urlsplit


def safe_local_continuation(value: str | None, default: str = "/dashboard") -> str:
    """Accept only same-origin absolute paths for sign-in continuation."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return default
    if "\\" in value or any(ord(character) < 32 for character in value):
        return default
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc:
        return default
    return value
