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

from ..redact import redact

# ``is_mutation_document`` lives in ``_common`` so the shared executor can use it
# to decide retry-safety; it is re-exported here because this module (and its
# tests) is its original home and read-only enforcement consults it directly.
from ._common import execute_operation, is_mutation_document

__all__ = ["is_mutation_document", "register"]

# The generator's CREDENTIAL_OPERATIONS: redaction hides the credential they create, and a new API key
# ends the old one, so running them would only lock the user out. Matches inside strings too.
_CREDENTIAL_OPERATION = re.compile(r"\b(?:createApiKey|generatePasswordLink)\b")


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
            "mutation string and an optional variables object, which is sent as written "
            "(nulls and JSON text included). When the server is in "
            "read-only mode, mutations and block strings (triple quotes) are rejected. "
            "createApiKey and generatePasswordLink are always rejected: create API keys in the "
            "GreyMatter portal, and use send_forgot_password for password resets. Values are "
            "replaced with [redacted] when their field name, or the name/key beside them, looks "
            "like a secret (password, token, API key). Secrets inside other text are not detected."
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
                mutation, or if ``query`` is a mutation that names an operation whose
                only result is a credential — checked here, before any request is sent.
        """
        # Enforce the read-only safety switch for the escape hatch. The detection
        # is intentionally conservative (see is_mutation_document).
        if read_only and is_mutation_document(query):
            raise ValueError(
                "Server is in read-only mode (GREYMATTER_READ_ONLY); mutations, and documents "
                "that cannot be parsed, are refused. So are block strings (triple quotes): pass the "
                "text as a variable or in an ordinary string."
            )
        if is_mutation_document(query) and _CREDENTIAL_OPERATION.search(query):
            raise ValueError(
                "Not sent: createApiKey and generatePasswordLink return a credential that this tool "
                "hides, and a new API key invalidates the old one. Create API keys in the GreyMatter "
                "portal (Settings > API Key Management); use send_forgot_password for a password reset. "
                "If the name is only part of a text, pass that text as a variable."
            )
        # verbatim: the clean-up for generated tools would drop a null that clears a value and turn
        # a String holding JSON into a list.
        data = await execute_operation(query, variables, customer_slug=customer_slug, verbatim=True)
        return redact(data)
