import hmac
import hashlib
import os
import json
import re
from contextvars import ContextVar, Token
from contextlib import contextmanager
from collections.abc import Iterator

from fastapi import Header, HTTPException, status


_current_principal_id: ContextVar[str | None] = ContextVar("nads_principal_id", default=None)


async def require_api_key(
    authorization: str | None = Header(default=None),
) -> str:
    """Authenticate an admin, operator, or read-only bearer key."""
    role, principal_id = _authenticate_identity(authorization)
    _current_principal_id.set(principal_id)
    return role


async def require_operator(
    authorization: str | None = Header(default=None),
) -> str:
    """Require a key allowed to execute provider calls or change state."""
    role, principal_id = _authenticate_identity(authorization)
    _current_principal_id.set(principal_id)
    if role not in {"admin", "operator"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An operator or admin bearer token is required for this action.",
        )
    return role


def _authenticate(authorization: str | None) -> str:
    return _authenticate_identity(authorization)[0]


def _named_operators():
    """Deployment-managed key digests let a trusted operator rotate keys without changing ownership."""
    try:
        values = json.loads(os.getenv("NADS_OPERATOR_IDENTITIES", "{}"))
    except (TypeError, ValueError):
        return {}
    if not isinstance(values, dict) or len(values) > 256:
        return {}
    result = {}
    for name, digest in values.items():
        if (not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", name) or not isinstance(digest, str)
                or not re.fullmatch(r"[a-f0-9]{64}", digest) or digest in result):
            return {}
        result[digest] = "user_" + name
    return result


def active_principal(owner_id):
    return not (owner_id or "").startswith("user_") or owner_id in _named_operators().values()


def _authenticate_identity(authorization: str | None) -> tuple[str, str]:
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

    identities = _named_operators()
    if not active_keys and not identities:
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

    matches = [
        (role, key)
        for role, key in active_keys
        if hmac.compare_digest(supplied_key.encode(), key.encode())
    ]
    if not matches and identities and len(supplied_key) >= 32:
        digest = hashlib.sha256(supplied_key.encode()).hexdigest()
        for stored, identity in identities.items():
            if hmac.compare_digest(digest, stored):
                return "operator", identity
    if not matches:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Prefer the strongest role when an installation reuses one key value.
    for role in ("admin", "operator", "read_only"):
        key = next((key for matched_role, key in matches if matched_role == role), None)
        if key is not None:
            # Persist only a one-way credential identity. Never store or return
            # the bearer key itself. Rotating a key creates a new budget owner.
            principal_id = "credential_" + hashlib.sha256(key.encode("utf-8")).hexdigest()
            return role, principal_id

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="A valid bearer token is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_principal_id() -> str | None:
    return _current_principal_id.get()


def bind_principal_id(principal_id: str | None) -> Token:
    return _current_principal_id.set(principal_id)


def reset_principal_id(token: Token) -> None:
    _current_principal_id.reset(token)


@contextmanager
def principal_scope(principal_id: str | None) -> Iterator[None]:
    """Bind a persisted API-credential owner while a background job executes."""
    token = bind_principal_id(principal_id)
    try:
        yield
    finally:
        reset_principal_id(token)
