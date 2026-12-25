import pytest
from fastmcp import FastMCP

from greymatter_mcp import __version__, config
from greymatter_mcp.server import build_server


def test_build_server(monkeypatch):
    monkeypatch.setenv("GREYMATTER_API_KEY", "test-api-key-1")
    config.reset_config_cache()
    mcp = build_server()
    assert isinstance(mcp, FastMCP)
    assert mcp.version == __version__
    config.reset_config_cache()


@pytest.mark.parametrize(("read_only", "warns"), [("", True), ("true", False)])
def test_startup_says_when_writes_are_enabled(monkeypatch, caplog, read_only, warns):
    monkeypatch.setenv("GREYMATTER_API_KEY", "test-api-key-1")
    monkeypatch.setenv("GREYMATTER_READ_ONLY", read_only)
    config.reset_config_cache()
    build_server()
    assert ("Write tools are enabled" in caplog.text) is warns
    config.reset_config_cache()
