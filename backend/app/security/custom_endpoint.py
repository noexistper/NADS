from urllib.parse import urlsplit


def validate_custom_api_endpoint(endpoint: str) -> str:
    try:
        parsed = urlsplit(endpoint)
        hostname = (parsed.hostname or "").lower()
    except ValueError as error:
        raise ValueError("Custom API endpoint is invalid.") from error

    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "Custom API endpoint must be an HTTP(S) URL without embedded credentials, query, or fragment."
        )

    if parsed.scheme == "http" and hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise ValueError(
            "Remote custom API endpoints must use HTTPS. HTTP is allowed only for loopback endpoints."
        )

    return endpoint.rstrip("/")
