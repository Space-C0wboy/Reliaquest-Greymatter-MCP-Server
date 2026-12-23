"""The read-only guard, reached the way a client reaches it: a graphql_query tool call."""

import json

import pytest
from fastmcp import Client

from greymatter_mcp import config
from greymatter_mcp.client import shutdown_client
from greymatter_mcp.server import build_server

BLOCK = '"""'
# Each one is a single-operation document a GraphQL server would run as a mutation.
MUTATIONS = {
    "plain": "mutation { a }",
    "comment ended by a lone CR": "#\rmutation { a }",
    "hash inside strings": 'fragment F on Q { x(q: "#a") }\nmutation { a(q: "#b") { ...F }\n}',
    "hash inside block strings": (
        f"fragment F on Q {{ x(q: {BLOCK}#a{BLOCK}) }}\nmutation {{ a(q: {BLOCK}#b{BLOCK}) }}"
    ),
    "escaped block quote": (
        f"fragment F on Q {{ x(q: {BLOCK}\\{BLOCK} {{ {BLOCK}) }}\nmutation {{ a }}"
    ),
    "escaped quote": 'fragment F on Q { x(q: "\\" { ") }\nmutation { a }',
    "leading BOM": "\ufeffmutation { a }",
    "leading comma": ",mutation { a }",
    "comment ended by U+2028": "#x\u2028mutation { a }",
    "comment ended by U+2029": "#x\u2029mutation { a }",
}
UNSCANNABLE = {
    "unterminated string": '{ a(q: "x) }',
    "unterminated block string": f"{{ a(q: {BLOCK}x) }}",
    "unbalanced braces": "{ a } }",
    "illegal character": "{ a ; b }",
}
QUERIES = {
    "shorthand": "{ a }",
    "operation named mutation": "query mutation { a }",
    "commented-out mutation": "# mutation { a }\nquery { a }",
    "keyword in a block string": f"query {{ a(q: {BLOCK}\n}} mutation {{\n{BLOCK}) }}",
    "object default value": "query Q($f: F = {a: [1, -2.5e3]}) @d(x: {y: $f}) { a(f: $f) { ...F } }",
}


@pytest.fixture
async def call(monkeypatch, httpx_mock):
    monkeypatch.setenv("GREYMATTER_API_KEY", "k")
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "true")
    config.reset_config_cache()
    await shutdown_client()

    async def _call(query):
        async with Client(build_server()) as client:
            return await client.call_tool("graphql_query", {"query": query}, raise_on_error=False)

    yield _call
    await shutdown_client()
    config.reset_config_cache()


@pytest.mark.parametrize("query", [*MUTATIONS.values(), *UNSCANNABLE.values()])
@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
async def test_read_only_never_sends(call, httpx_mock, query):
    httpx_mock.add_response(json={"data": {"a": 1}}, is_reusable=True)
    result = await call(query)
    assert httpx_mock.get_requests() == []
    assert result.is_error


@pytest.mark.parametrize("query", QUERIES.values(), ids=QUERIES.keys())
async def test_read_only_still_sends_queries(call, httpx_mock, query):
    httpx_mock.add_response(json={"data": {"a": 1}})
    result = await call(query)
    assert not result.is_error
    assert json.loads(httpx_mock.get_requests()[0].content)["query"] == query


@pytest.mark.parametrize("query", [*MUTATIONS.values(), *UNSCANNABLE.values()])
async def test_possible_mutation_is_sent_once_on_a_gateway_error(
    call, httpx_mock, monkeypatch, query
):
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "false")
    config.reset_config_cache()
    monkeypatch.setattr("greymatter_mcp.client.random.uniform", lambda *a: 0)
    httpx_mock.add_response(status_code=503, is_reusable=True)
    result = await call(query)
    assert result.is_error
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.parametrize(
    ("query", "data", "expected"),
    [
        pytest.param(
            "{ apiKeys { id key lastUsedAt } }",
            {"apiKeys": [{"id": "1", "key": "s3cret", "lastUsedAt": "2026-12-01"}]},
            {"apiKeys": [{"id": "1", "key": "[redacted]", "lastUsedAt": "2026-12-01"}]},
            id="API key list",
        ),
        pytest.param(
            "mutation { createApiKey { success apiKey { id key } } }",
            {"createApiKey": {"success": True, "apiKey": {"id": "1", "key": "s3cret"}}},
            {"createApiKey": {"success": True, "apiKey": {"id": "1", "key": "[redacted]"}}},
            id="new API key",
        ),
        pytest.param(
            "mutation { generatePasswordLink { link success } }",
            {"generatePasswordLink": {"link": "https://x.example/s3cret", "success": True}},
            {"generatePasswordLink": {"link": "[redacted]", "success": True}},
            id="password link",
        ),
        pytest.param(
            "{ a { apiKey clientSecret } }",
            {"a": {"apiKey": "s3cret", "clientSecret": "s3cret"}},
            {"a": {"apiKey": "[redacted]", "clientSecret": "[redacted]"}},
            id="secret-named fields",
        ),
        pytest.param(
            "{ drpAlert { value { key link } } }",
            {"drpAlert": {"value": {"key": "severity", "link": "https://x.example"}}},
            {"drpAlert": {"value": {"key": "severity", "link": "https://x.example"}}},
            id="ordinary key and link stay visible",
        ),
    ],
)
async def test_raw_query_results_are_redacted(call, httpx_mock, monkeypatch, query, data, expected):
    if query.startswith("mutation"):
        monkeypatch.setenv("GREYMATTER_READ_ONLY", "false")
        config.reset_config_cache()
    httpx_mock.add_response(json={"data": data})
    result = await call(query)
    assert json.loads(result.content[0].text) == expected


@pytest.mark.parametrize("key", ["s3cret\nrest", "s3cret\x07", "s3cret\u00e9"])
def test_api_key_that_cannot_be_a_header_is_refused_unseen(monkeypatch, key):
    monkeypatch.setenv("GREYMATTER_API_KEY", key)
    config.reset_config_cache()
    with pytest.raises(config.ConfigError, match="GREYMATTER_API_KEY") as error:
        build_server()
    assert "s3cret" not in str(error.value)
