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
    | (?: passwords?(?:[\W_]?hash)? | passwd | passphrase | passcode | otp | pwd | secrets? | credentials?
        | (?<!page)(?<!page_)(?<!next)(?<!next_)(?<!continuation)(?<!continuation_)tokens?
        | authorization(?:[\W_]?header)? | bearer | cookies?
        | (?:token|secret|authentication)[\W_]?value
        | (?:api|access|private|ssh|signing|encryption|secret)[\W_]?keys?
        | password[\W_]?(?:reset[\W_]?)?link
      )$
    """,
    re.IGNORECASE | re.VERBOSE,
)
# createApiKey, apiKeyById, regenerateApiKeyForUser: whatever returns an API key object.
_API_KEY_OBJECT = re.compile(r"api[\W_]?key", re.IGNORECASE)
# "API key" labels a secret; "Leaked credentials" is an alert title, and its value is data.
# Whole words that say what happened to it: "Phishing Simulator API key" is a product's key.
_INCIDENT = re.compile(
    r"\b(?:leaked|stolen|exposed|compromised|breached|reused|weak|expired|phished"
    r"|suspicious|anomalous|unsecured|invalid)\b",
    re.IGNORECASE,
)
# Where an object with a secret name (apiKey, generatePasswordLink, ...) holds the secret itself.
_SECRET_PARTS = {"value", "key", "link"}
# Paging layers between such a field and its objects.
_WRAPPERS = {"edges", "node", "nodes", "items", "data", "result", "results"}


def redact(value: Any, name: str = "", in_secret: bool = False) -> Any:
    """Return a copy of ``value`` (stored under ``name``) with its secrets blanked."""
    if isinstance(value, dict):
        secret_object = (
            in_secret
            or _any_secret([name, value.get("__typename")])
            or bool(_API_KEY_OBJECT.search(name))
        )
        secret_pair = _any_secret([value.get("name"), value.get("key"), value.get("field")])
        return {
            k: redact(
                v,
                "secret"
                if (secret_object and k in _SECRET_PARTS) or (secret_pair and k == "value")
                else k,
                secret_object and k in _WRAPPERS,
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v, name, in_secret) for v in value]
    # None, "" and true/false reveal nothing worth hiding.
    if value is None or value == "" or isinstance(value, bool):
        return value
    if isinstance(value, int | float) and name.lower().endswith(
        ("tokens", "passwords", "secrets", "credentials")
    ):
        return value  # a count
    return "[redacted]" if _SECRET_NAME.search(name) else value


def _any_secret(labels: list[Any]) -> bool:
    return any(
        isinstance(label, str)
        and _SECRET_NAME.search(label.rstrip(" :"))
        and not _is_title(label.rstrip(" :"))
        for label in labels
    )


def _is_title(label: str) -> bool:
    return " " in label and bool(_INCIDENT.search(label))
