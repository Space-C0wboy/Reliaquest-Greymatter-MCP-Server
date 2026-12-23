"""Blank secrets, recognised by field name, in anything shown to the model.

The OpenCTI-MCP-Server repo has its own variant (``opencti_mcp/tools/graphql.py``): consider both
when changing one.
"""

from __future__ import annotations

import re
from typing import Any

# shortcut: matches names only, so a GraphQL alias, or a secret inside a longer text, still gets
# through. This stops an accidental leak; the API key's own permissions limit a deliberate one.
# Anchored at the end, so passwordLastSet or exposedCredentialAlerts is not taken for a secret.
_SECRET_NAME = re.compile(
    r"""
    ^pass$
    | (?: password(?:[\W_]?hash)? | passwd | passphrase | pwd | secret | credentials?
        | (?<!page)(?<!page_)(?<!next)(?<!next_)(?<!continuation)(?<!continuation_)tokens?
        | authorization(?:[\W_]?header)? | bearer | cookies?
        | (?:token|secret|authentication)[\W_]?value
        | (?:api|access|private|ssh|signing|encryption|secret)[\W_]?keys? | api[\W_]?key[\W_]?by[\W_]?id
        | password[\W_]?(?:reset[\W_]?)?link
      )$
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Where an object with a secret name (apiKey, generatePasswordLink, ...) holds the secret itself.
_SECRET_PARTS = {"value", "key", "link"}


def redact(value: Any, name: str = "") -> Any:
    """Return a copy of ``value`` (stored under ``name``) with its secrets blanked."""
    if isinstance(value, dict):
        labels = [name, value.get("__typename")]
        secret_object = _any_secret(labels)
        secret_pair = _any_secret([value.get("name"), value.get("key")])
        return {
            k: redact(
                v,
                "secret"
                if (secret_object and k in _SECRET_PARTS) or (secret_pair and k == "value")
                else k,
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v, name) for v in value]
    # None, "" and true/false reveal nothing worth hiding.
    if value is None or value == "" or isinstance(value, bool):
        return value
    return "[redacted]" if _SECRET_NAME.search(name) else value


def _any_secret(labels: list[Any]) -> bool:
    return any(isinstance(label, str) and _SECRET_NAME.search(label) for label in labels)
