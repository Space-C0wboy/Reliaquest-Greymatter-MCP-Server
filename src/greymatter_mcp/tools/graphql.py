"""The generic ``graphql_query`` escape-hatch tool.

Not every GreyMatter operation has a dedicated generated tool. This module
provides one catch-all tool that runs an arbitrary GraphQL document, so an AI
assistant can reach any part of the API. Because that bypasses the per-tool
read-only filtering, it also contains ``is_mutation_document`` — a defensive
parser that decides whether a raw document is a mutation, so read-only mode can
reject mutations submitted through this back door.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import Field

# ``is_mutation_document`` lives in ``_common`` so the shared executor can use it
# to decide retry-safety; it is re-exported here because this module (and its
# tests) is its original home and read-only enforcement consults it directly.
from ._common import execute_operation, is_mutation_document

__all__ = ["is_mutation_document", "register"]

# The OpenCTI-MCP-Server repo carries a variant of this redaction (``opencti_mcp/tools/graphql.py``):
# fix both. shortcut: matches field names only, so a GraphQL alias still gets a value through. This
# stops an accidental leak; the API key's own permissions are what limit a deliberate one.
_SECRET_KEY = re.compile(
    r"^pass$|passw|passphrase|secret|credential|token$|authentication_?value|(access|private)_?key",
    re.IGNORECASE,
)
# GreyMatter returns an API key in a field named just "key", which elsewhere is an ordinary name.
_API_KEY = re.compile(r"api_?keys?$", re.IGNORECASE)


def _redact(value: Any, secret: bool = False, in_api_key: bool = False) -> Any:
    """Blank strings under a secret-named key, at any depth, and ``key`` inside an API key object."""
    if isinstance(value, dict):
        return {
            k: _redact(
                v,
                secret
                or bool(_SECRET_KEY.search(k))
                or (in_api_key and k.lower() == "key")
                or (isinstance(v, str) and bool(_API_KEY.search(k))),
                in_api_key or bool(_API_KEY.search(k)),
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(v, secret, in_api_key) for v in value]
    return "[redacted]" if secret and isinstance(value, str) and value else value


def register(mcp: FastMCP, *, read_only: bool) -> None:
    """Register the ``graphql_query`` tool on the FastMCP server.

    Args:
        mcp: The FastMCP server to attach the tool to.
        read_only: When True, the tool refuses mutation documents at call time
            (it is still registered so read operations remain available).
    """

    @mcp.tool(
        name="graphql_query",
        description=(
            "Run an arbitrary GraphQL document against the GreyMatter API. Use this "
            "for operations not covered by a dedicated tool. Provide the full query/"
            "mutation string and an optional variables object. When the server is in "
            "read-only mode, mutation documents are rejected. Values of secret-named fields "
            "(passwords, tokens, API keys) come back as [redacted]."
        ),
        annotations={"readOnlyHint": read_only, "destructiveHint": not read_only},
    )
    async def graphql_query(
        query: Annotated[str, Field(description="The full GraphQL query or mutation document.")],
        variables: Annotated[
            dict | None,
            Field(default=None, description="Variables object for the document."),
        ] = None,
        customer_slug: Annotated[
            str | None,
            Field(default=None, description="Override the x-reliaquest-customer (OpCo) header."),
        ] = None,
    ) -> Any:
        """Execute the caller-supplied GraphQL document and return its data.

        Args:
            query: The full GraphQL document to run.
            variables: Optional variables object for the document.
            customer_slug: Optional OpCo override for the x-reliaquest-customer
                header on multi-OpCo accounts.

        Returns:
            The operation's ``data`` payload, with secret values redacted.

        Raises:
            ValueError: if the server is read-only and ``query`` is detected as a
                mutation — checked here, before any request is sent.
        """
        # Enforce the read-only safety switch for the escape hatch. The detection
        # is intentionally conservative (see is_mutation_document).
        if read_only and is_mutation_document(query):
            raise ValueError(
                "Server is in read-only mode (GREYMATTER_READ_ONLY); mutations, and documents "
                "that cannot be parsed, are refused."
            )
        # Delegate to the shared executor, which normalizes variables and runs the
        # document via the shared client.
        return _redact(await execute_operation(query, variables, customer_slug=customer_slug))
