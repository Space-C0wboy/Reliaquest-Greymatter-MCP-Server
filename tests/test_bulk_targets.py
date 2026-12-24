"""A bulk write whose filter is empty must never be sent: it might apply to everything."""

import pytest
from fastmcp import Client

from greymatter_mcp import config
from greymatter_mcp.client import shutdown_client
from greymatter_mcp.server import build_server

FILTER_TOOLS = [
    "assign_drp_alerts",
    "bulk_update_drp_alert_state",
    "un_watch_drp_alerts",
    "unassign_drp_alerts",
    "watch_drp_alerts",
]
BLANK = [{}, None, {"alertFingerprints": [""], "assignees": {"assignees": []}, "changed": " "}]
RAW = "mutation M($input: I!) { x: unassignDRPAlerts(input: $input) { success } }"
RAW_KEYS = "mutation M($user: ID) { deleteApiKeys(user: $user) { success } }"


@pytest.fixture
async def call(monkeypatch):
    monkeypatch.setenv("GREYMATTER_API_KEY", "test-api-key-1")
    monkeypatch.setenv("GREYMATTER_READ_ONLY", "false")
    config.reset_config_cache()
    await shutdown_client()

    async def _call(tool, args):
        async with Client(build_server()) as client:
            return await client.call_tool(tool, args, raise_on_error=False)

    yield _call
    await shutdown_client()
    config.reset_config_cache()


@pytest.mark.parametrize(
    ("tool", "args"),
    [(tool, {"input": {"comment": "c", "filter": f}}) for tool in FILTER_TOOLS for f in BLANK]
    + [
        ("unassign_drp_alerts", {"input": {"comment": "c"}}),
        ("unassign_drp_alerts", {"input": '{"filter": {}}'}),
        (
            "bulk_add_drp_alert_comment",
            {"input": {"comment": "c", "bulkCommentBy": {"filter": {}}}},
        ),
        ("delete_api_keys", {}),
        ("delete_api_keys", {"user": ""}),
        ("graphql_query", {"query": RAW, "variables": {"input": {"filter": {}}}}),
        (
            "graphql_query",
            {"query": "mutation { unassignDRPAlerts(input: {filter: {}}) { success } }"},
        ),
        ("graphql_query", {"query": RAW_KEYS}),
    ],
)
async def test_blank_target_is_never_sent(call, httpx_mock, tool, args):
    result = await call(tool, args)
    assert result.is_error
    assert httpx_mock.get_requests() == []


@pytest.mark.parametrize(
    ("tool", "args"),
    [(tool, {"input": {"filter": {"active": False}}}) for tool in FILTER_TOOLS]
    + [
        ("unassign_drp_alerts", {"input": '{"filter": {"alertExternalIds": ["1"]}}'}),
        ("bulk_add_drp_alert_comment", {"input": {"bulkCommentBy": {"filter": {"active": True}}}}),
        ("delete_api_keys", {"user": "u1"}),
        ("graphql_query", {"query": RAW, "variables": {"input": {"filter": {"active": True}}}}),
        ("graphql_query", {"query": RAW_KEYS, "variables": {"user": "u1"}}),
        ("graphql_query", {"query": '{ __type(name: "deleteApiKeys") { name } }'}),
    ],
)
async def test_named_target_is_sent(call, httpx_mock, tool, args):
    httpx_mock.add_response(json={"data": {"a": 1}})
    result = await call(tool, args)
    assert not result.is_error
    assert len(httpx_mock.get_requests()) == 1
