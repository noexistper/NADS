import hmac
import os

from fastapi import Header, HTTPException, status


def require_api_key(
    authorization: str | None = Header(default=None),
) -> str:
    """Authenticate an admin, operator, or read-only bearer key."""

    return _authenticate(authorization)


def require_operator(
    authorization: str | None = Header(default=None),
) -> str:
    """Require a key allowed to execute provider calls or change state."""

    role = _authenticate(authorization)
    if role not in {"admin", "operator"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An operator or admin bearer token is required for this action.",
        )
    return role


def _authenticate(authorization: str | None) -> str:
    configured_keys = (
        ("admin", os.getenv("NADS_API_KEY")),
        ("operator", os.getenv("NADS_OPERATOR_API_KEY")),
        ("read_only", os.getenv("NADS_READONLY_API_KEY")),
    )
    active_keys = [
        (role, key)
        for role, key in configured_keys
        if key
    ]

    if not active_keys:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Versioned API routes are disabled until NADS_API_KEY, "
                "NADS_OPERATOR_API_KEY, or NADS_READONLY_API_KEY is configured."
            ),
        )

    scheme, separator, supplied_key = (authorization or "").partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not supplied_key
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    matched_roles = [
        role
        for role, key in active_keys
        if hmac.compare_digest(supplied_key, key)
    ]
    if not matched_roles:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Prefer the strongest role when an installation reuses one key value.
    for role in ("admin", "operator", "read_only"):
        if role in matched_roles:
            return role

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="A valid bearer token is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )
