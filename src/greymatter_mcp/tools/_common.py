"""Shared helpers used by every generated GreyMatter tool.

The generated domain tools (incidents, tasks, etc.) are thin wrappers: each
collects its arguments and then hands a GraphQL document plus variables to this
module to actually run. Centralizing that here keeps the generated code small and
puts the two argument-normalization rules MCP requires in one place:

- ``drop_none``  — don't send variables the caller left unset.
- ``coerce_json`` — repair complex arguments that an MCP client serialized as a
  JSON string instead of a real object/array.

``execute_operation`` ties both together and dispatches via the shared client.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..client import get_client

# One pass over GraphQL's lexical tokens. Strings and comments have to be recognised together:
# a "#" inside a string is not a comment, and a quote inside a comment is not a string. A comment
# ends at LF *or* a lone CR (GraphQL spec, LineTerminator). graphql-java before v14 also ended one at
# U+2028 and U+2029, so a comment holding either is left unmatched and the document is refused.
# Strings are as strict: an old lexer drops what it cannot read and carries on, so the text of a
# string it rejects can run as code. That is also why the newer \u{...} escape is refused, and every
# block string: servers disagree about where one ends.
_GRAPHQL_TOKEN = re.compile(
    r"""
      (?P<skip> [ \t\r\n,\ufeff]+
              | \#[^\r\n\u2028\u2029]*
              # string: one line, not a block string, and only the escapes every server knows
              | "(?!"")(?:\\(?:["\\/bfnrt]|u[0-9A-Fa-f]{4})
                       |[^"\\\x00-\x08\x0a-\x1f\u2028\u2029])*"
              | [0-9.+\-!$&:=@|]+ )
    | (?P<open> [({\[] )
    | (?P<close> [)}\]] )
    | (?P<name> [A-Za-z_][A-Za-z0-9_]* )
    """,
    re.VERBOSE,
)


def is_mutation_document(query: str) -> bool:
    """Return True unless every definition in the GraphQL document is known not to be a mutation.

    Used for two decisions that must both fail closed: read-only mode refuses the document, and
    ``execute_operation`` never retries it (a mutation is not idempotent). So a document that does
    not tokenise, has unbalanced brackets, or holds a block string or an unknown kind of definition
    counts as a mutation too. Every definition is checked, because fragments may precede the operation.

    The OpenCTI-MCP-Server repo carries a copy of this scanner (``opencti_mcp/client.py``): fix both.

    Args:
        query: A raw GraphQL document string.
    """
    pos = depth = 0
    at_definition = True  # the next top-level token starts a new definition
    while pos < len(query):
        token = _GRAPHQL_TOKEN.match(query, pos)
        if token is None:
            return True
        pos = token.end()
        if token["open"]:
            depth += 1
            at_definition = False  # "{" here is the anonymous query shorthand
        elif token["close"]:
            depth -= 1
            if depth < 0:
                return True
            # Only a selection set's "}" ends a definition; variables and directives sit in "(...)".
            at_definition = depth == 0 and token["close"] == "}"
        elif token["name"] and depth == 0 and at_definition:
            if token["name"] not in ("query", "subscription", "fragment"):
                return True
            at_definition = False
    return depth != 0


def drop_none(variables: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``variables`` with all ``None`` values removed.

    Args:
        variables: The raw variables dict, where optional/unset arguments arrive
            as ``None``.

    Returns:
        A new dict containing only the keys whose value is not ``None``.

    Why: GraphQL distinguishes "argument omitted" from "argument explicitly null".
    Sending ``None`` for an optional variable can trigger validation errors or
    overwrite a value with null, so unset arguments must be dropped entirely.
    """
    return {k: v for k, v in variables.items() if v is not None}


def coerce_json(value: Any) -> Any:
    """Parse a JSON string that encodes an object or array back into Python.

    Many GraphQL variables are input objects (filters, orders) or lists. MCP
    clients sometimes serialize such complex tool arguments as a JSON *string*
    (the generated params are loosely typed), but the GraphQL endpoint requires
    real objects/arrays ("Expected type 'Map' but was 'String'"). This recovers
    them. Plain scalar strings (cursors, ids) don't start with `{`/`[`, so they
    pass through untouched; anything that fails to parse is left as-is.

    Args:
        value: A single variable value of any type.

    Returns:
        The parsed object/array if ``value`` was a JSON string encoding one;
        otherwise ``value`` unchanged.
    """
    # Only strings are candidates for repair; everything else is already typed.
    if isinstance(value, str):
        # Look at the first non-whitespace char to cheaply decide whether this
        # could be a JSON object/array before attempting a full parse.
        stripped = value.lstrip()
        if stripped[:1] in ("{", "["):
            try:
                parsed = json.loads(stripped)
            except (ValueError, TypeError):
                # Looked like JSON but wasn't valid — leave the original string
                # untouched and let the API report a meaningful error if needed.
                return value
            # Guard against edge cases like a quoted scalar; only swap in the
            # parsed result when it really is a container type.
            if isinstance(parsed, (dict, list)):
                return parsed
    return value


# Bulk writes that pick their targets by a filter or an optional user -> where that is in the variables.
# The vendor does not say whether an empty one means "none" or "all", so it is never sent.
_BULK_TARGETS: dict[str, tuple[str, ...]] = {
    "assignDRPAlerts": ("input", "filter"),
    "bulkAddDrpAlertComment": ("input", "bulkCommentBy"),
    "bulkUpdateDrpAlertState": ("input", "filter"),
    "unWatchDRPAlerts": ("input", "filter"),
    "unassignDRPAlerts": ("input", "filter"),
    "watchDRPAlerts": ("input", "filter"),
    "deleteApiKeys": ("user",),
}


def _is_blank(value: Any) -> bool:
    """Return True if ``value`` holds nothing but nulls, blank strings and empty containers."""
    if isinstance(value, dict):
        return all(_is_blank(v) for v in value.values())
    if isinstance(value, list):
        return all(_is_blank(v) for v in value)
    return value is None or (isinstance(value, str) and not value.strip())


def _refuse_blank_bulk_target(query: str, variables: dict[str, Any]) -> None:
    """Raise ValueError if the mutation ``query`` names a bulk write whose target is missing or blank."""
    for operation, path in _BULK_TARGETS.items():
        if not re.search(rf"\b{operation}\b", query):
            continue
        target: Any = variables
        for key in path:
            target = target.get(key) if isinstance(target, dict) else None
        if _is_blank(target):
            where = ".".join(path)
            raise ValueError(
                f"Not sent: {operation} needs a non-empty `{where}`. An empty one might apply to "
                f"everything. In graphql_query, pass it in the variables as `{where}`, not inline."
            )


async def execute_operation(
    query: str,
    variables: dict[str, Any] | None = None,
    *,
    customer_slug: str | None = None,
    verbatim: bool = False,
) -> Any:
    """Run a GraphQL document through the shared client.

    Args:
        query: The GraphQL query or mutation document to execute.
        variables: Optional variables for the document. ``None`` is treated as an
            empty mapping.
        customer_slug: Optional override for the x-reliaquest-customer (OpCo)
            header, to target a specific company on multi-OpCo accounts.
        verbatim: Send ``variables`` as written. For hand-written variables
            (``graphql_query``), where a null or a JSON text is meant as it is.

    Returns:
        The ``data`` payload returned by the client for the operation.

    Raises:
        ValueError: if a bulk write does not say what it applies to (``_BULK_TARGETS``).

    Unless ``verbatim``, two normalization steps mirror the helpers above: first ``drop_none``
    removes unset variables, then ``coerce_json`` repairs any that arrived as JSON
    strings — so the API always receives clean, correctly typed variables.
    """
    # Drop unset vars first, then coerce the survivors so we never waste effort
    # parsing values that were going to be discarded anyway.
    cleaned = variables or {}
    if not verbatim:
        cleaned = {k: coerce_json(v) for k, v in drop_none(cleaned).items()}
    is_mutation = is_mutation_document(query)
    if is_mutation:
        _refuse_blank_bulk_target(query, cleaned)
    # Reuse the process-wide client (handles auth, base URL, and timeouts).
    client = await get_client()
    # Only queries are safe to retry. A mutation that succeeds server-side but
    # whose response is lost (read timeout, gateway 5xx) would be re-sent on a
    # retry and run twice — duplicate comments, duplicate API keys, a playbook
    # run twice. Mutations are not idempotent, so they go out exactly once.
    return await client.execute(
        query,
        cleaned,
        customer_slug=customer_slug,
        retryable=not is_mutation,
    )
