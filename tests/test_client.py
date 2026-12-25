import traceback

import httpx
import pytest

from greymatter_mcp.client import GreyMatterClient
from greymatter_mcp.config import Config
from greymatter_mcp.errors import GreyMatterAPIError, GreyMatterGraphQLError


def _cfg(**over):
    base = dict(
        api_key="test-api-key-1",
        base_url="https://gm.example/graphql",
        customer_slug=None,
        read_only=False,
        timeout=5.0,
        log_level="INFO",
        http_host="127.0.0.1",
        http_port=8765,
    )
    base.update(over)
    return Config(**base)


async def test_execute_returns_data(httpx_mock):
    httpx_mock.add_response(json={"data": {"incidents": {"totalCount": 0}}})
    client = GreyMatterClient(_cfg())
    out = await client.execute("query { incidents { totalCount } }")
    assert out == {"incidents": {"totalCount": 0}}
    req = httpx_mock.get_request()
    assert req.headers["x-api-key"] == "test-api-key-1"
    await client.close()


async def test_graphql_errors_raise(httpx_mock):
    httpx_mock.add_response(json={"errors": [{"message": "bad enum"}], "data": None})
    client = GreyMatterClient(_cfg())
    with pytest.raises(GreyMatterGraphQLError) as ei:
        await client.execute("query { x }")
    assert "bad enum" in str(ei.value)
    await client.close()


async def test_http_error_raises(httpx_mock):
    httpx_mock.add_response(status_code=401, json={"message": "unauthorized"})
    client = GreyMatterClient(_cfg())
    with pytest.raises(GreyMatterAPIError) as ei:
        await client.execute("query { x }")
    assert ei.value.status_code == 401
    await client.close()


async def test_customer_slug_header_per_call(httpx_mock):
    httpx_mock.add_response(json={"data": {"ok": True}})
    client = GreyMatterClient(_cfg())
    await client.execute("query { ok }", customer_slug="opco-7")
    assert httpx_mock.get_request().headers["x-reliaquest-customer"] == "opco-7"
    await client.close()


async def test_default_customer_slug_from_config(httpx_mock):
    httpx_mock.add_response(json={"data": {"ok": True}})
    client = GreyMatterClient(_cfg(customer_slug="default-opco"))
    await client.execute("query { ok }")
    assert httpx_mock.get_request().headers["x-reliaquest-customer"] == "default-opco"
    await client.close()


async def test_retries_on_503_then_succeeds(httpx_mock):
    httpx_mock.add_response(status_code=503)
    httpx_mock.add_response(json={"data": {"ok": True}})
    client = GreyMatterClient(_cfg())
    out = await client.execute("query { ok }")
    assert out == {"ok": True}
    assert len(httpx_mock.get_requests()) == 2
    await client.close()


async def test_retries_on_network_error_then_succeeds(httpx_mock):
    import httpx

    httpx_mock.add_exception(httpx.ConnectError("boom"))
    httpx_mock.add_response(json={"data": {"ok": True}})
    client = GreyMatterClient(_cfg())
    out = await client.execute("query { ok }")
    assert out == {"ok": True}
    assert len(httpx_mock.get_requests()) == 2
    await client.close()


async def test_graphql_error_joins_multiple_messages(httpx_mock):
    httpx_mock.add_response(
        json={"errors": [{"message": "first"}, {"message": "second"}], "data": None}
    )
    client = GreyMatterClient(_cfg())
    with pytest.raises(GreyMatterGraphQLError) as ei:
        await client.execute("query { x }")
    msg = str(ei.value)
    assert "first" in msg and "second" in msg
    await client.close()


def test_parse_retry_after_seconds_and_cap():
    from greymatter_mcp.client import _MAX_RETRY_AFTER_SECONDS, _parse_retry_after

    assert _parse_retry_after("2") == 2.0
    assert _parse_retry_after(None) is None
    assert _parse_retry_after("not-a-date") is None
    # The client caps applied Retry-After at _MAX_RETRY_AFTER_SECONDS; the parser
    # itself returns the raw value, so just assert it parses large values.
    assert _parse_retry_after("120") == 120.0
    assert _MAX_RETRY_AFTER_SECONDS == 60.0


async def test_raises_after_exhausting_retries_on_5xx(httpx_mock):
    for _ in range(3):
        httpx_mock.add_response(status_code=503)
    client = GreyMatterClient(_cfg())
    with pytest.raises(GreyMatterAPIError):
        await client.execute("query { x }")
    assert len(httpx_mock.get_requests()) == 3
    await client.close()


async def test_mutation_not_retried_on_5xx(httpx_mock):
    # A mutation is not idempotent: a 502 must surface immediately as a hard
    # failure on the FIRST attempt, with exactly one request sent — never retried.
    httpx_mock.add_response(status_code=502)
    client = GreyMatterClient(_cfg())
    with pytest.raises(GreyMatterAPIError):
        await client.execute("mutation m { x }", retryable=False)
    assert len(httpx_mock.get_requests()) == 1
    await client.close()


async def test_mutation_not_retried_on_network_error(httpx_mock):
    # Same exactly-once guarantee for transport-level failures: a ConnectError on
    # a non-retryable call raises immediately without a second attempt.
    import httpx

    httpx_mock.add_exception(httpx.ConnectError("boom"))
    client = GreyMatterClient(_cfg())
    with pytest.raises(GreyMatterAPIError):
        await client.execute("mutation m { x }", retryable=False)
    assert len(httpx_mock.get_requests()) == 1
    await client.close()


@pytest.mark.parametrize(
    ("reply", "warned"),
    [
        (httpx.ReadTimeout(""), True),
        (httpx.ConnectError("boom"), False),  # never sent
        ({"status_code": 502}, True),
        ({"status_code": 400, "json": {"message": "bad input"}}, False),
        ({"text": "<html>"}, True),
        ({"json": {"errors": [{"message": "e"}], "data": {"addComment": {"id": "c-1"}}}}, True),
        ({"json": {"errors": [{"message": "e"}], "data": None}}, True),
        ({"json": {"errors": [{"message": "e"}]}}, False),  # refused before it ran
    ],
)
async def test_a_write_with_an_unknown_outcome_says_so(httpx_mock, reply, warned):
    if isinstance(reply, Exception):
        httpx_mock.add_exception(reply)
    else:
        httpx_mock.add_response(**reply)
    async with GreyMatterClient(_cfg()) as client:
        with pytest.raises((GreyMatterAPIError, GreyMatterGraphQLError)) as caught:
            await client.execute("mutation m { x }", retryable=False)
    assert ("may have been applied" in str(caught.value)) is warned


async def test_a_query_timeout_is_named_without_a_write_warning(httpx_mock, monkeypatch):
    monkeypatch.setattr("greymatter_mcp.client.random.uniform", lambda *_: 0)
    for _ in range(3):
        httpx_mock.add_exception(httpx.ReadTimeout(""))
    async with GreyMatterClient(_cfg()) as client:
        with pytest.raises(GreyMatterAPIError) as caught:
            await client.execute("query { x }")
    assert str(caught.value) == "HTTP 0: Network error: ReadTimeout"


async def test_query_still_retries_on_502_then_succeeds(httpx_mock):
    # Read operations remain retryable: a 502 followed by a 200 retries and
    # returns the data.
    httpx_mock.add_response(status_code=502)
    httpx_mock.add_response(json={"data": {"ok": True}})
    client = GreyMatterClient(_cfg())
    out = await client.execute("query q { ok }")
    assert out == {"ok": True}
    assert len(httpx_mock.get_requests()) == 2
    await client.close()


async def test_execute_operation_does_not_retry_mutations(httpx_mock, monkeypatch):
    # End-to-end: routing a mutation through execute_operation (which every tool
    # uses) must flip retryable off so the 502 is not retried.
    import greymatter_mcp.tools._common as common

    httpx_mock.add_response(status_code=502)
    test_client = GreyMatterClient(_cfg())

    async def _fake_get_client():
        return test_client

    monkeypatch.setattr(common, "get_client", _fake_get_client)
    with pytest.raises(GreyMatterAPIError):
        await common.execute_operation("mutation m { createThing { id } }")
    assert len(httpx_mock.get_requests()) == 1
    await test_client.close()


async def test_non_json_error_body_is_handled(httpx_mock):
    # 500 is retryable, so every attempt returns the non-JSON body; the final
    # attempt must surface a GreyMatterAPIError without choking on the text body.
    for _ in range(3):
        httpx_mock.add_response(
            status_code=500, text="upstream boom", headers={"content-type": "text/plain"}
        )
    client = GreyMatterClient(_cfg())
    with pytest.raises(GreyMatterAPIError):
        await client.execute("query { x }")
    await client.close()


@pytest.mark.parametrize("status", [200, 400])
@pytest.mark.parametrize("as_json", [True, False])
async def test_our_own_key_is_blanked_when_the_server_repeats_it(httpx_mock, status, as_json):
    """The server or a proxy may quote the request's headers back at us."""
    async with GreyMatterClient(_cfg(api_key="example-key-123")) as client:
        key = client._config.api_key
        echo = f"bad header Bearer {key}"
        reply = {"json": {"message": echo, "data": {"note": echo}}} if as_json else {"text": echo}
        httpx_mock.add_response(status_code=status, **reply)
        try:
            shown = str(await client.execute("query { x }"))
        except GreyMatterAPIError as e:
            shown = f"{e} {e.body}"
    assert key not in shown
    assert status == 200 and not as_json or "[redacted]" in shown


async def test_our_own_key_is_blanked_in_a_network_error(httpx_mock):
    async with GreyMatterClient(_cfg(api_key="example-key-123")) as client:
        key = client._config.api_key
        httpx_mock.add_exception(httpx.RemoteProtocolError(f"illegal status line: {key}"))
        with pytest.raises(GreyMatterAPIError) as caught:
            await client.execute("mutation { x }", retryable=False)
    assert key not in "".join(traceback.format_exception(caught.value))


@pytest.mark.parametrize("status", [200, 400])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
@pytest.mark.parametrize("as_json", [True, False])
async def test_our_own_key_is_blanked_however_it_is_encoded(httpx_mock, status, encoding, as_json):
    key = "example/key-123"
    escaped = "".join(f"\\u{ord(c):04x}" for c in key)
    slashes = key.replace("/", "\\/")
    text = f'{{"message": "{escaped}", "data": {{"{key}": ["{slashes}"]}}}}' if as_json else key
    async with GreyMatterClient(_cfg(api_key=key)) as client:
        httpx_mock.add_response(
            status_code=status,
            content=text.encode(encoding),
            headers={"content-type": f"text/plain; charset={encoding}"},
        )
        try:
            shown = str(await client.execute("query { x }"))
        except GreyMatterAPIError as e:
            shown = f"{e} {e.body}"
    assert key not in shown
    assert "[redacted]" in shown


@pytest.mark.parametrize("body", [{}, {"message": "maintenance"}, [], "maintenance"])
async def test_a_reply_without_data_is_an_error(httpx_mock, body):
    httpx_mock.add_response(json=body)
    async with GreyMatterClient(_cfg()) as client:
        with pytest.raises(GreyMatterAPIError, match="no data.*may have been applied"):
            await client.execute("mutation m { x }", retryable=False)
