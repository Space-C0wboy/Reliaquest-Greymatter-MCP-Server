import json

import pytest
from fastmcp import Client, FastMCP

from greymatter_mcp import config
from greymatter_mcp.client import shutdown_client
from greymatter_mcp.server import build_server
from greymatter_mcp.tools import register_all


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("GREYMATTER_API_KEY", "test-api-key-1")
    config.reset_config_cache()
    yield
    config.reset_config_cache()


async def _tool_names(mcp) -> set[str]:
    tools = {t.name: t for t in await mcp.list_tools()}
    return set(tools.keys())


async def test_read_write_registers_mutations(monkeypatch):
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "false")
    config.reset_config_cache()
    mcp = FastMCP(name="t")
    register_all(mcp)
    names = await _tool_names(mcp)
    assert "incidents" in names
    assert "acknowledge_incident" in names
    assert "graphql_query" in names


async def test_read_only_hides_mutations(monkeypatch):
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "true")
    config.reset_config_cache()
    mcp = FastMCP(name="t")
    register_all(mcp)
    names = await _tool_names(mcp)
    assert "incidents" in names
    assert "acknowledge_incident" not in names
    assert "graphql_query" in names


async def test_clients_can_tell_reads_from_writes(monkeypatch):
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "false")
    config.reset_config_cache()
    async with Client(build_server()) as client:
        tools = {t.name: t.annotations for t in await client.list_tools()}
    assert all(tools.values())
    assert tools["incidents"].read_only_hint is True
    for name in ("close_incident", "delete_user", "graphql_query"):
        assert tools[name].read_only_hint is False
        assert tools[name].destructive_hint is True


async def test_every_tool_is_marked_read_only_in_read_only_mode(monkeypatch):
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "true")
    config.reset_config_cache()
    server = build_server()
    async with Client(server) as client:
        tools = await client.list_tools()
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


def test_instructions_say_returned_text_is_untrusted():
    assert "untrusted" in build_server().instructions


# The bulk DRP tools refuse an input without a filter.
_INPUT = {"filter": {"active": True}, "bulkCommentBy": {"filter": {"active": True}}}


def _dummy(schema):
    return {"integer": 1, "number": 1, "boolean": True, "array": [], "object": {}}.get(
        schema.get("type"), "x"
    )


async def test_every_hint_matches_the_document_the_tool_sends(monkeypatch, httpx_mock):
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "false")
    config.reset_config_cache()
    await shutdown_client()
    httpx_mock.add_response(json={"data": {}}, is_reusable=True)
    wrong, writes = [], 0
    async with Client(build_server()) as client:
        for tool in await client.list_tools():
            if tool.name == "graphql_query":
                continue
            schema = tool.input_schema
            args = {k: _dummy(schema["properties"][k]) for k in schema.get("required", [])}
            if "input" in args:
                args["input"] = _INPUT
            await client.call_tool(tool.name, args)
            document = json.loads(httpx_mock.get_requests()[-1].content)["query"]
            assert document.startswith(("query", "mutation"))
            is_write = document.startswith("mutation")
            writes += is_write
            hints = tool.annotations
            if (hints.read_only_hint, bool(hints.destructive_hint)) != (not is_write, is_write):
                wrong.append(tool.name)
    await shutdown_client()
    assert wrong == []
    assert writes > 50


async def test_rate_limit_is_not_described_as_the_remaining_budget():
    server = build_server()
    tools = {t.name: t.description for t in await server.list_tools()}
    assert "not the remaining budget" in tools["rate_limit"]
    assert "not the remaining API budget" in server.instructions
