from urllib.parse import urlsplit

from core.config.settings import settings


def trusted_cimd_host(client_id: str) -> str | None:
    """Return the configured trusted host for an HTTPS client metadata URL."""
    try:
        parsed = urlsplit(client_id)
        port = parsed.port
    except ValueError:
        return None
    allowed_hosts = {
        host.strip().lower()
        for host in settings.AUTH_OAUTH_CIMD_ALLOWED_HOSTS.split(",")
        if host.strip()
    }
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or host not in allowed_hosts
        or port not in (None, 443)
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return None
    return host


def is_mcp_oauth_client(client_id: str | None) -> bool:
    """Keep every OAuth client able to reach MCP isolated from the regular API."""
    if not client_id:
        return False
    return (
        client_id in {settings.AUTH_MCP_CLIENT_ID, "bahia-mcp"}
        or client_id in settings.AUTH_OAUTH_CONFIDENTIAL_CLIENTS
        or client_id.startswith(("bahia-gemini-", "bahia-perplexity-"))
        or trusted_cimd_host(client_id) is not None
    )


def safe_oauth_redirect_uri(uri: object) -> bool:
    if not isinstance(uri, str) or not uri or len(uri) > 500 or "*" in uri:
        return False
    if uri != uri.strip() or any(ord(char) < 32 for char in uri):
        return False
    try:
        parsed = urlsplit(uri)
        port = parsed.port
    except ValueError:
        return False
    if parsed.username is not None or parsed.password is not None or parsed.fragment:
        return False
    if parsed.scheme == "https":
        return bool(parsed.hostname)
    return (
        parsed.scheme == "http"
        and parsed.hostname in {"localhost", "127.0.0.1"}
        and port is not None
        and 1 <= port <= 65535
    )
