"""Access-token extraction for HTTP requests.

The server derives the user from the JWT: the client never chooses its
identity, and the model cannot change the sender, the recipient or the
permissions of an operation.
"""

from fastapi import Request


def extract_access_token(request: Request) -> str | None:
    """Access token of the request: ``Bearer`` header or cookie."""
    auth_source = request.headers.get("Authorization") or request.cookies.get(
        "access_token"
    )
    if not auth_source:
        return None
    if auth_source.lower().startswith("bearer "):
        return auth_source.split(" ", 1)[1]
    return auth_source
