"""Exception types raised by the GreyMatter GraphQL client.

These two exceptions let callers distinguish *where* a request went wrong, which
matters because the two failure modes look very different at the HTTP layer:

- ``GreyMatterAPIError`` — the request never produced a usable GraphQL response.
  This covers transport failures (DNS, timeout, connection reset) and any non-2xx
  HTTP status (401 auth, 429 rate limit, 5xx server error, etc.).
- ``GreyMatterGraphQLError`` — the HTTP call *succeeded* (200 OK) but the GraphQL
  operation itself failed and the response body carried an ``errors`` array.

Keeping them separate means tool code can, for example, retry/back off on a
transport error but surface a GraphQL validation error straight to the user.
"""

from __future__ import annotations

import json
from typing import Any

from .redact import redact


class GreyMatterAPIError(RuntimeError):
    """Transport-level or non-2xx HTTP failure talking to the GreyMatter API.

    Raised when there is no valid GraphQL response to parse — e.g. the connection
    failed, or the server returned a status code outside 2xx. The attributes carry
    enough context to log or display the failure and to branch on the status code
    (e.g. treat 429 as rate-limited).

    Args:
        status_code: The HTTP status returned by the server (or a synthetic code
            chosen by the caller when no real response was received).
        message: Human-readable description of what went wrong.
        body: The raw response body, when available, for debugging/logging.
    """

    def __init__(self, status_code: int, message: str, body: Any = None):
        # Compose a single readable summary for the base RuntimeError message so
        # that str(exc) is useful even when nobody inspects the attributes.
        super().__init__(f"HTTP {status_code}: {message}")
        self.status_code = status_code  # numeric HTTP status, e.g. 401, 429, 503
        self.message = message  # short description of the failure
        self.body = body  # raw response payload, if any, for diagnostics


class GreyMatterGraphQLError(RuntimeError):
    """Raised when a GraphQL response carries a non-empty ``errors`` array.

    GraphQL returns HTTP 200 even for operation-level errors (bad field, failed
    validation, resolver exception), so a successful HTTP call can still represent
    a failed operation. That is *why* this is a separate type from
    ``GreyMatterAPIError`` — the transport was fine, but the operation was not.

    Args:
        errors: The ``errors`` value from the GraphQL response: normally a list of
            dicts with a ``message`` key. Anything that is not a list is wrapped in one.
        data: The partial ``data`` payload, if the server returned any alongside
            the errors (GraphQL permits partial results). Shown, redacted, in the message.
        hint: Advice for the caller, added at the end of the message.
    """

    def __init__(self, errors: Any, data: Any = None, hint: str = ""):
        # The spec says a list of objects; a gateway may send one object or bare strings.
        if not isinstance(errors, list):
            errors = [errors]
        # Flatten every error's "message" into one semicolon-joined string. Fall
        # back to the redacted entry if an entry lacks "message", and to a generic label if
        # the list somehow yields no text at all.
        messages = (
            "; ".join(
                str((e.get("message") if isinstance(e, dict) else None) or redact(e))
                for e in errors
            )
            or "unknown GraphQL error"
        )
        # The message is all a tool's caller sees, so the partial data has to be in it.
        partial = (
            f". Partial data: {json.dumps(redact(data), ensure_ascii=False)}"
            if data is not None
            else ""
        )
        super().__init__(f"GraphQL error: {messages}{partial}{f'.{hint}' if hint else ''}")
        self.errors = errors  # full list of GraphQL error objects, preserved as-is
        self.data = data  # any partial data the server returned with the errors
