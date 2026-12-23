"""No dedicated tool may return a live credential: whatever a tool returns stays in a transcript."""

import json
from pathlib import Path

import pytest
from fastmcp import Client
from test_generator import _load_generator

from greymatter_mcp import config
from greymatter_mcp.client import shutdown_client
from greymatter_mcp.server import build_server


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setenv("GREYMATTER_API_KEY", "k")
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "false")
    config.reset_config_cache()
    await shutdown_client()
    async with Client(build_server()) as c:
        yield c
    await shutdown_client()
    config.reset_config_cache()


async def test_tools_that_only_mint_a_credential_are_not_offered(client):
    names = {t.name for t in await client.list_tools()}
    assert not names & {"generate_password_link", "create_api_key"}
    assert {"send_forgot_password", "api_keys", "delete_api_key_by_id"} <= names


async def test_api_keys_does_not_ask_for_the_key(client, httpx_mock):
    httpx_mock.add_response(json={"data": {"apiKeys": []}})
    await client.call_tool("api_keys", {})
    fields = json.loads(httpx_mock.get_requests()[0].content)["query"].split()
    assert "lastUsedAt" in fields
    assert "key" not in fields


def test_generator_keeps_them_out(tmp_path):
    def request(query):
        return {"name": "r", "request": {"body": {"mode": "graphql", "graphql": {"query": query}}}}

    collection = tmp_path / "c.json"
    items = [
        request("query apiKeys { apiKeys { id key lastUsedAt } }"),
        request("mutation createApiKey { createApiKey { apiKey { key } } }"),
        request("mutation generatePasswordLink { generatePasswordLink { link } }"),
    ]
    collection.write_text(json.dumps({"item": [{"name": "Keys", "item": items}]}), encoding="utf-8")
    out = tmp_path / "out"
    _load_generator().generate(collection, out, tmp_path / "E.md")
    source = Path(out / "keys.py").read_text(encoding="utf-8")
    assert "{ id lastUsedAt }" in source
    assert "createApiKey" not in source
    assert "generatePasswordLink" not in source
