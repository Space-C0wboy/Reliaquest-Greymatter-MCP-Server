import pytest

from greymatter_mcp.errors import GreyMatterAPIError, GreyMatterGraphQLError


def test_api_error_carries_status_and_body():
    err = GreyMatterAPIError(503, "Service Unavailable", body={"x": 1})
    assert err.status_code == 503
    assert err.body == {"x": 1}
    assert "503" in str(err)


def test_graphql_error_summarizes_messages():
    errors = [{"message": "bad enum"}, {"message": "no perms"}]
    err = GreyMatterGraphQLError(errors)
    assert err.errors == errors
    assert "bad enum" in str(err)
    assert "no perms" in str(err)


def test_graphql_error_shows_partial_data_redacted():
    err = GreyMatterGraphQLError(
        [{"message": "e"}], data={"user": {"id": "u-1", "password": "hunter2"}}
    )
    assert "u-1" in str(err)
    assert "hunter2" not in str(err)


@pytest.mark.parametrize("errors", [["boom"], {"message": "boom"}, "boom"])
def test_graphql_error_keeps_the_message_of_an_odd_errors_value(errors):
    assert str(GreyMatterGraphQLError(errors)) == "GraphQL error: boom"
