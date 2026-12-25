"""The read-only guard, reached the way a client reaches it: a graphql_query tool call."""

import json

import httpx
import pytest
from fastmcp import Client

from greymatter_mcp import config
from greymatter_mcp.client import shutdown_client
from greymatter_mcp.server import build_server

# Each one is a single-operation document a GraphQL server would run as a mutation.
MUTATIONS = {
    "plain": "mutation { a }",
    "comment ended by a lone CR": "#\rmutation { a }",
    "hash inside strings": 'fragment F on Q { x(q: "#a") }\nmutation { a(q: "#b") { ...F }\n}',
    "escaped quote": 'fragment F on Q { x(q: "\\" { ") }\nmutation { a }',
    "leading BOM": "\ufeffmutation { a }",
    "leading comma": ",mutation { a }",
    "invalid escape": 'fragment F on Mutation { b(q: "\\q1)} mutation {...F} #") }',
    "short unicode escape": r'{ a(q: "\u12") }',
    "braced unicode escape": r'{ a(q: "\u{1F600}") }',
    "U+2028 in a string": '{ a(q: "\u2028") }',
    "U+2029 in a string": '{ a(q: "\u2029") }',
    "control character in a string": '{ a(q: "\x01") }',
    "comment ended by U+2028": "#x\u2028mutation { a }",
    "comment ended by U+2029": "#x\u2029mutation { a }",
}
UNSCANNABLE = {
    "unterminated string": '{ a(q: "x) }',
    "block string": '{ a(q: """x""") }',
    "empty block string": '{ a(q: """""") }',
    "unterminated block string": '{ a(q: """x) }',
    "unbalanced braces": "{ a } }",
    "illegal character": "{ a ; b }",
    "closing before opening": "{ a } } {",
    "unclosed brace": "{ a",
    "unclosed parenthesis": "{ a } query (",
    "type extension": "extend type T { a }",
    "schema definition": "schema { query: Q }",
}
QUERIES = {
    "shorthand": "{ a }",
    "leading BOM": "\ufeff{ a }",
    "every valid escape": r'{ a(q: "\" \\ \/ \b \f \n \r \t \u00e9 \uD83D\uDE00") }',
    "tab and non-ASCII in a string": '{ a(q: "\t\u00e9\U0001f600") }',
    "empty strings": '{ a(q: "", r: ["" "x"]) }',
    "triple quotes in a comment": '# """\n{ a }',
    "leading comma": ",{ a }",
    "operation named mutation": "query mutation { a }",
    "commented-out mutation": "# mutation { a }\nquery { a }",
    "keyword in a string": 'query { a(q: "} mutation {") }',
    "object default value": "query Q($f: F = {a: [1, -2.5e3]}) @d(x: {y: $f}) { a(f: $f) { ...F } }",
}


@pytest.fixture
async def call(monkeypatch, httpx_mock):
    monkeypatch.setenv("GREYMATTER_API_KEY", "test-api-key-1")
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


async def test_refusal_says_what_to_do_about_a_block_string(call):
    result = await call(UNSCANNABLE["block string"])
    assert "text as a variable" in result.content[0].text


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
            "{ a }",
            {"createApiKey": {"success": True, "apiKey": {"id": "1", "key": "s3cret"}}},
            {"createApiKey": {"success": True, "apiKey": {"id": "1", "key": "[redacted]"}}},
            id="new API key",
        ),
        pytest.param(
            "{ a }",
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
async def test_raw_query_results_are_redacted(call, httpx_mock, query, data, expected):
    httpx_mock.add_response(json={"data": data})
    result = await call(query)
    assert json.loads(result.content[0].text) == expected


@pytest.mark.parametrize(
    ("query", "sent"),
    [
        ("mutation { createApiKey { success apiKey { id key } } }", False),
        ("mutation { generatePasswordLink { link success } }", False),
        ("mutation { k: createApiKey { apiKey { k: key } } }", False),
        ("fragment F on Mutation { createApiKey { success } } mutation { ...F }", False),
        ('mutation { a(t: """x""") createApiKey { success } }', False),
        ('mutation { deleteApiKeyById(id: "1") { success } }', True),
        ('{ __type(name: "createApiKey") { name } }', True),
    ],
)
async def test_credential_creating_mutation_is_refused_with_writes_on(
    call, httpx_mock, monkeypatch, query, sent
):
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "false")
    config.reset_config_cache()
    if sent:
        httpx_mock.add_response(json={"data": {"a": 1}})
    result = await call(query)
    assert len(httpx_mock.get_requests()) == sent
    assert result.is_error is not sent
    assert sent or "portal" in result.content[0].text


@pytest.mark.parametrize("key", ["s3cret\nrest", "s3cret\x07", "s3cret\u00e9"])
def test_api_key_that_cannot_be_a_header_is_refused_unseen(monkeypatch, key):
    monkeypatch.setenv("GREYMATTER_API_KEY", key)
    config.reset_config_cache()
    with pytest.raises(config.ConfigError, match="GREYMATTER_API_KEY") as error:
        build_server()
    assert "s3cret" not in str(error.value)


async def _redacted(call, httpx_mock, data):
    httpx_mock.add_response(json={"data": data})
    return json.loads((await call("{ a }")).content[0].text)


COUNTS = {"tokens", "passwords", "secrets", "credentials"}
SECRET_NAMES = [
    "secrets", "passwords", "passcode", "otp", "totp",
    "pass", "password", "db_passwd", "passphrase", "pwd", "passwordHash", "clientSecret", "secretKey",
    "secretValue", "credential", "credentials", "authToken", "tokens", "tokenValue", "Authorization",
    "authorizationHeader", "authenticationValue", "bearer", "cookie", "Set-Cookie", "cookies",
    "apiKey", "api_keys", "X-Api-Key", "accessKey", "privateKey", "sshKey", "signingKey",
    "encryptionKey", "passwordLink", "passwordResetLink",
]  # fmt: skip


@pytest.mark.parametrize("name", SECRET_NAMES)
async def test_secret_named_values_are_redacted(call, httpx_mock, name):
    data = {
        "text": {name: "s3cret"},
        "number": {name: 1},
        "list": {name: ["s3cret"]},
        "pairs": [
            {"name": name, "value": "s3cret"},
            {"key": name, "value": 1},
            {"field": name, "value": "s3cret"},
        ],
        "object": {name: {"id": "1", "value": "s3cret"}},
    }
    assert await _redacted(call, httpx_mock, data) == {
        "text": {name: "[redacted]"},
        "number": {name: 1 if name in COUNTS else "[redacted]"},  # a count, not a secret
        "list": {name: ["[redacted]"]},
        "pairs": [
            {"name": name, "value": "[redacted]"},
            {"key": name, "value": "[redacted]"},
            {"field": name, "value": "[redacted]"},
        ],
        "object": {name: {"id": "1", "value": "[redacted]"}},
    }


@pytest.mark.parametrize(
    "label",
    [
        "AWS Secret Access Key",
        "Azure AD Client Secret",
        "LDAP bind account password",
        "PhishER API Key",
        "Exposure Management API Key",
        "Phishing Simulator API Key",
        "LeakCheck API key",
        "Weakpass token",
        "Phished.io API Key",
        "API Key:",
    ],
)
async def test_value_beside_a_longer_secret_label_is_redacted(call, httpx_mock, label):
    data = {"fields": [{"name": label, "value": "s3cret"}]}
    shown = await _redacted(call, httpx_mock, data)
    assert shown == {"fields": [{"name": label, "value": "[redacted]"}]}


@pytest.mark.parametrize("layer", ["data", "result"])
async def test_key_one_layer_down_in_an_api_key_field_is_redacted(call, httpx_mock, layer):
    data = {"apiKeys": {layer: [{"id": "1", "key": "s3cret"}]}}
    shown = await _redacted(call, httpx_mock, data)
    assert shown == {"apiKeys": {layer: [{"id": "1", "key": "[redacted]"}]}}


@pytest.mark.parametrize(
    "parent",
    [
        {"x": {"__typename": "ApiKey"}},
        {"apiKeyById": {}},
        {"createApiKey": {}},
        {"regenerateApiKeyForUser": {}},
    ],
)
async def test_key_of_an_api_key_object_is_redacted(call, httpx_mock, parent):
    ((name, fields),) = parent.items()
    data = {name: {**fields, "id": "1", "key": "s3cret"}}
    assert await _redacted(call, httpx_mock, data) == {name: {**data[name], "key": "[redacted]"}}


@pytest.mark.parametrize(
    "data",
    [
        {"passwordLastSet": "2026-12-01", "passwordPolicy": "strong"},
        {
            "nextPageToken": "abc",
            "page_token": "abc",
            "nextToken": "abc",
            "continuationToken": "abc",
        },
        {"exposedCredentialAlerts": [{"id": "1", "title": "t", "value": "v", "key": "k"}]},
        {"sendForgotPassword": {"success": True, "user": {"email": "a@x.example"}}},
        {"user": {"password": None, "secret": "", "hasPassword": True, "bypass": "x"}},
        {"riskFactorKeys": ["a"], "actionKey": "a", "publicKey": "a", "accessKeyId": "a"},
        {
            "alerts": [
                {"name": "Leaked credentials", "value": "v"},
                {"key": "Stolen API key", "value": "v"},
                {"name": "Compromised password", "value": "v"},
                {"name": "User account with exposed secret", "value": "v"},
                {"name": "Unsecured Credentials", "value": "v"},
                {"key": "Anomalous Token", "value": 17},
            ]
        },
        {"usage": {"tokens": 500, "totalTokens": 9, "exposedPasswords": 3}},
        {"edges": [{"node": {"key": "k", "value": "v"}}]},
        {"fields": [{"name": "severity", "value": "high"}, {"key": "status", "value": "open"}]},
    ],
)
async def test_ordinary_fields_stay_visible(call, httpx_mock, data):
    assert await _redacted(call, httpx_mock, data) == data


@pytest.mark.parametrize(
    "body",
    [
        {"input": {"apiKey": "s3cret", "id": "visible"}},
        {"error": {"authToken": "s3cret", "id": "visible"}},
        [{"password": "s3cret", "id": "visible"}],
    ],
)
async def test_http_error_body_is_redacted(call, httpx_mock, body):
    httpx_mock.add_response(status_code=400, json=body)
    result = await call("{ a }")
    assert result.is_error
    assert "s3cret" not in result.content[0].text
    assert "visible" in result.content[0].text


@pytest.mark.parametrize(
    "wrap",
    [
        lambda key: {"edges": [{"cursor": "c", "node": key}]},
        lambda key: {"nodes": [key]},
        lambda key: {"items": [[key]]},
    ],
    ids=["edges", "nodes", "items"],
)
async def test_key_inside_a_connection_is_redacted(call, httpx_mock, wrap):
    sent = {"apiKeys": wrap({"id": "1", "key": "s3cret", "user": {"key": "visible"}})}
    shown = {"apiKeys": wrap({"id": "1", "key": "[redacted]", "user": {"key": "visible"}})}
    assert await _redacted(call, httpx_mock, sent) == shown


async def test_plain_text_error_body_is_cut_short(call, httpx_mock):
    httpx_mock.add_response(status_code=400, text="<html>gateway said no " + "x" * 5000 + "s3cret")
    text = (await call("{ a }")).content[0].text
    assert "gateway said no" in text
    assert "s3cret" not in text
    assert len(text) < 400


@pytest.mark.parametrize("message", [{}, {"message": None}])
async def test_graphql_error_without_a_message_is_redacted(call, httpx_mock, message):
    error = {**message, "extensions": {"apiKey": "s3cret", "code": "visible"}}
    httpx_mock.add_response(json={"errors": [error]})
    text = (await call("{ a }")).content[0].text
    assert "s3cret" not in text
    assert "visible" in text


@pytest.mark.parametrize(
    "label", ["API Key", "Client Secret", "db password", "My API key", "leaked_credentials"]
)
async def test_value_beside_a_secret_label_is_redacted(call, httpx_mock, label):
    sent = {"settings": [{"name": label, "value": "s3cret"}]}
    shown = {"settings": [{"name": label, "value": "[redacted]"}]}
    assert await _redacted(call, httpx_mock, sent) == shown


async def test_status_line_that_repeats_our_key_is_not_logged(call, httpx_mock, caplog):
    caplog.set_level("DEBUG")
    extensions = {"reason_phrase": b"bad test-api-key-1"}
    httpx_mock.add_callback(lambda request: httpx.Response(400, extensions=extensions))
    assert (await call("{ a }")).is_error
    assert "test-api-key-1" not in caplog.text
