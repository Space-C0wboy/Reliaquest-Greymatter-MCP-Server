# Changelog

## [Unreleased]

## [0.3.0] - 2026-12-25

### Changed
- httpx is now capped below 0.29, the newest line the tests can run on (`pytest-httpx` pins 0.27 or 0.28). Dependabot
  skips 0.29 and later until then.
- A release now runs the CI checks before it builds, and the version is set only in `greymatter_mcp/__init__.py`.

### Fixed
- A reply with HTTP 200 but no `data` (for example a maintenance notice) is now an error. Before, it looked like an
  empty success, even for a write. An `errors` value that is not a list of objects now shows its message instead of
  crashing.
- `graphql_query` sends your variables as written. Before, it dropped a top-level `null` and turned a text holding
  JSON into a list or object. Give objects and lists as JSON values: JSON text is no longer converted for this tool.
- `graphql_query` refuses `createApiKey` and `generatePasswordLink` before sending anything. In 0.2.0 it ran them and hid
  the result, so a new API key ended the old one and could not be read. Create keys in the portal.
- `incident` returns the text of its comments and `reference_list` the values of its rows. `access_group`, `pod`, `role`,
  `user` and `access_control_policy` return their members. All of them returned only cursors before. `task` still
  returns only the number of comments, and its description now says so.
- A write that may have run although its reply was lost or incomplete (timeout, 5xx, unreadable reply, GraphQL error with
  `data`) now says so in its error, so it is checked before it is repeated. A network error names its type (a timeout
  had no text), and a GraphQL error shows the partial `data` that came with it, for queries too.
- The server instructions, the README and the description of `rate_limit` no longer say it shows the remaining budget or
  current usage. It returns only `cost`, whose meaning the vendor's collection does not give.
- The README and the missing-key error no longer send users of an installed server to a `.env` file, which works only in
  a source checkout. The server now logs a warning at startup when write tools are enabled.
- Bulk writes no longer go out without a target, because the vendor does not say whether an empty filter means "all".
  `assign_drp_alerts`, `unassign_drp_alerts`, `watch_drp_alerts`, `un_watch_drp_alerts`, `bulk_update_drp_alert_state` and
  `bulk_add_drp_alert_comment` refuse a missing or blank filter, and `delete_api_keys` now requires `user`.
  `graphql_query` applies the same check, so for these operations it needs the target in its variables, not inline.
- MCP clients are now told this package's version. Before, they were told the version of FastMCP.
- The example variables in tool descriptions no longer show arguments the tool rejects (`retain_incident`,
  `release_incident`, `unresolve_incident`, `update_task_retained_status`).
- Example variables that are cut short now start with the required arguments (26 tools, such as `create_user`).

## [0.2.0] - 2026-12-24

### Security
- Read-only mode could be bypassed through `graphql_query`: a mutation placed after a comment ended by a lone CR, or
  behind strings containing `#`, was not recognised and was sent (and retried on a gateway error). The document is now
  tokenised in one pass, and one that cannot be parsed is refused in read-only mode and never retried.
  The same goes for a comment containing U+2028 or U+2029, which some older GraphQL servers treat as a line end,
  and for a string with an invalid escape, a `\u{...}` escape or a raw control character. Read-only mode also refuses
  block strings (`"""`), because servers disagree about where one ends: use a variable or an ordinary string.
- `graphql_query` replaces API keys, password links and the values of other secret-named fields with `[redacted]`.
  That includes name/value pairs such as `{name: "Authorization", value: ...}`. The README lists what it misses.
- If the server or a proxy repeats `GREYMATTER_API_KEY` in a reply, it is replaced with `[redacted]` in results and errors,
  also when the reply is escaped or UTF-16. httpx no longer logs each request, since that line quotes the server.
- The body of an HTTP error is redacted the same way before it is shown, as is a GraphQL error
  without a message. A plain-text or HTML error page is cut to 200 characters.
- A `GREYMATTER_API_KEY` with a line break inside it was quoted in full in the tool's error and the log. Such a key is
  now refused at startup, without being shown.
- An unrecognised `GREYMATTER_READ_ONLY`, such as `enabled`, silently left writes on. It is now an error at startup.
- Tools now carry `readOnlyHint` / `destructiveHint`, so a client can ask before a write, and the server instructions
  say that text inside results is untrusted.
- dnspython 2.9.2 (was 2.8.0), fixing excessive CPU use in `dns.name.from_wire_parser()` (high; Dependabot #37).
  It comes in through email-validator (fastmcp-slim's `client` extra).
- httpx2 2.18.0 (was 2.16.0), with httpcore2 2.18.0 (SNYK-PYTHON-HTTPX2-23745948). It comes in through fastmcp.

### Removed
- `create_api_key` and `generate_password_link`: both returned a live credential into the model's transcript. Create
  keys in the portal; `send_forgot_password` still resets a password. `api_keys` no longer requests `key`.

### Changed
- fastmcp 4.2.9 or newer is required (locked at 4.2.10). Its HTTP server, bound to `127.0.0.1` by default,
  now answers `421` when the `Host` names another host (`403` for a foreign `Origin`); behind a proxy or tunnel, list
  the hostname in `FASTMCP_HTTP_ALLOWED_HOSTS` (see the README).
- **Python 3.11 or newer is required.** dnspython 2.9 dropped 3.10, which reached end-of-life in October 2026.
  CI now tests 3.11 and 3.12.

### Fixed
- `api_keys` and 21 other tools that select `roles` on a nested object (a user, access group, case, task, ...)
  no longer fail validation with `VariableTypeMismatch` (#32). The live schema types `User.roles(order:)` as
  `RoleFilter` while the root `roles` query takes `RoleOrder`, so the nested `order` argument and its `orderN`
  parameter are dropped (the root `roles` tool keeps `order`). Nested role lists use the server's default order.
  The generator applies the same change (`drop_nested_roles_order`), so regeneration keeps it.

## [0.1.7] - 2026-11-05

### Changed
- Moved to **fastmcp 4** (mcp SDK 2.3). Tool input schemas now carry `additionalProperties: false`, so calls with unexpected arguments are rejected.
- Dependency updates, including security fixes: authlib 1.9.1, joserfc 1.7.6, opentelemetry-api 1.45.1, mcp 1.30, pytest 9.

### CI
- Workflows run with a read-only token by default; jobs that publish get only the grants they need.
- ruff pinned at 0.17.3 with a `ruff format --check` step; the codebase is formatted.
- GitHub Actions pinned to full-length commit SHAs; Dependabot runs weekly with grouped minor/patch updates.

## [0.1.6] - 2026-06-10
### Fixed
- `is_mutation_document` now ignores GraphQL string literals when scanning, so a `}` or
  the word `mutation` inside a string value (e.g. `query { search(q: "} mutation") { id } }`)
  no longer misclassifies a read-only query as a mutation and rejects it. Both the
  brace-matcher and the top-level scan skip ordinary and block (`"""…"""`) strings
  (addresses the Codex review of PR #6).
- Corrected `__version__` (was left at `0.1.4` in the 0.1.5 release while `pyproject.toml`
  read `0.1.5`); both are now in sync.

## [0.1.5] - 2026-06-10
### Fixed
- Mutations are no longer retried. `GreyMatterClient.execute` gained a `retryable`
  flag; `execute_operation` sets it to `False` for mutation documents so a mutation
  whose response is lost (timeout/gateway 5xx) is never re-sent — preventing
  duplicate comments, API keys, and playbook runs.
- Corrected order-by variables mistyped as `RoleFilter` to `RoleOrder` across the
  generated documents (and their parameter descriptions), so servers that enforce
  variable-usage validation accept the affected queries. The fix is mirrored in the
  generator so regeneration preserves it.
### Security
- `is_mutation_document` now scans every operation in a document instead of stopping
  at the first, so a trailing mutation in a multi-operation document
  (`query a { x } mutation b { y }`) can no longer slip past read-only mode.
- The collection generator (`scripts/generate_from_collection.py`) confines a
  command-line collection path to the working-tree root, resolving symlinks before
  the check, so it cannot be pointed at arbitrary files outside the project
  (CWE-23 path traversal).
### Changed
- `LOG_LEVEL` is validated against the standard logging level names and fails fast
  with a `ConfigError` on a typo.
- Best-effort client shutdown now swallows any exception (not just `RuntimeError`)
  since `aclose()` on a closed event loop can raise anyio errors.
- The release workflow verifies the pushed `v*` tag matches the `pyproject` version
  before building.
- Moved `is_mutation_document` from `tools/graphql.py` to `tools/_common.py`
  (re-exported from `graphql.py`); removed the stale "PyPI publishing is pending"
  note from the README.

## [0.1.4] - 2026-06-08
### Removed
- Removed `docs/reliaquest-api-issues.md` and the server-side-issue notes from the README
  "Known limitations" section (and the dangling references to the file).

## [0.1.3] - 2026-06-08
### Changed
- Extensive teaching-style code documentation across the codebase (module/function
  docstrings + inline comments), including comments emitted into the generated tool
  modules. No behavior change.
- `User-Agent` header now derives from the package `__version__` instead of a hardcoded
  string.

## [0.1.2] - 2026-06-08
### Fixed
- Generator now prunes orphaned GraphQL variable declarations after a field/selection is
  stripped, fixing an `UnusedVariable` validation error that broke the `case` tool (#3).
### Changed
- Trim heavy mutation response selection sets (`retain_incident`, `release_incident`,
  `unresolve_incident`, `update_task_retained_status`) to a minimal confirmation to reduce
  payload and client-timeout risk (#1).
- Raise the default `GREYMATTER_TIMEOUT` from 30s to 60s — some mutations are slow
  server-side; the old default caused a wasteful retry before succeeding (#1).
- `create_case` tool description now notes that `state` is effectively required (the API
  returns `success=false` with no error if omitted) (#2).
### Notes
- Documented the single-item-getter "access denied" vendor behavior in
  `docs/reliaquest-api-issues.md` (#4).

## [0.1.1] - 2026-06-08
### Fixed
- Coerce JSON-string object/array arguments back into real objects before sending
  to GraphQL. MCP clients may serialize complex tool arguments (filters, orders,
  input objects) as JSON strings, which the API rejected with
  *"Expected type 'Map' but was 'String'"*. Affected all tools taking input-object
  or list variables (e.g. `incidents` with `incidentFilter`/`incidentOrder`).

## [0.1.0] - 2026-06-08
### Added
- Initial release of the ReliaQuest GreyMatter MCP server.
- 146 curated GraphQL tools across 22 domains (incidents, tasks, detections, playbooks, cases, DRP alerts, access groups, users, assets, and more), generated from the vendor Postman collection.
- Generic `graphql_query` escape-hatch tool for operations without a dedicated tool.
- Read-only mode (`GREYMATTER_READ_ONLY`) that hides all mutation tools.
- Multi-OpCo support via the `x-reliaquest-customer` header (`GREYMATTER_CUSTOMER_SLUG` / per-call `customer_slug`).
- Async GraphQL client with retry/backoff and GraphQL-error handling.
- Collection-driven tool generator and live-schema introspection script.
- stdio and HTTP transports.
