import pytest
import requests

from conftest import FakeResponse, FakeSession
from ebaygraphql import (
    ENDPOINT,
    CallBudget,
    CallBudgetExceeded,
    EbayGraphQLClient,
    EbayGraphQLError,
    EbayGraphQLRateLimitError,
    EbayGraphQLResponseError,
    EbayGraphQLTransportError,
)

TOKEN = "fake-test-token"


def client_with(*responses, **kwargs):
    session = FakeSession(list(responses))
    return EbayGraphQLClient(TOKEN, session=session, **kwargs), session


def test_post_with_required_headers():
    client, session = client_with(FakeResponse(200, {"data": {"ok": True}}))
    assert client.execute("query { x }", {"a": 1}, "Op") == {"ok": True}

    call = session.calls[0]
    assert call["url"] == ENDPOINT == "https://graphqlapi.ebay.com/graphql"
    assert call["headers"] == {
        "Authorization": f"Bearer {TOKEN}",
        "X-EBAY-C-MARKETPLACE-ID": "EBAY_DE",
        "Content-Type": "application/json",
    }
    assert call["json"] == {"query": "query { x }", "variables": {"a": 1}, "operationName": "Op"}


def test_token_callable_is_called_per_request():
    tokens = iter(["t1", "t2"])
    session = FakeSession([FakeResponse(200, {"data": {}}), FakeResponse(200, {"data": {}})])
    client = EbayGraphQLClient(lambda: next(tokens), session=session)
    client.execute("query { x }")
    client.execute("query { x }")
    assert [c["headers"]["Authorization"] for c in session.calls] == ["Bearer t1", "Bearer t2"]


def test_missing_token_raises_without_request():
    session = FakeSession([])
    client = EbayGraphQLClient(lambda: "", session=session)
    with pytest.raises(EbayGraphQLError):
        client.execute("query { x }")
    assert session.calls == []


def test_errors_array_raises_on_http_200_with_partial_data():
    body = {"data": {"partial": 1}, "errors": [{"message": "Insufficient scope"}]}
    client, _ = client_with(FakeResponse(200, body))
    with pytest.raises(EbayGraphQLResponseError) as exc_info:
        client.execute("query { x }")
    exc = exc_info.value
    assert exc.status_code == 200
    assert exc.data == {"partial": 1}
    assert exc.errors == [{"message": "Insufficient scope"}]
    assert "Insufficient scope" in str(exc)


def test_empty_errors_array_is_not_an_error():
    client, _ = client_with(FakeResponse(200, {"data": {"ok": 1}, "errors": []}))
    assert client.execute("query { x }") == {"ok": 1}


def test_errors_array_wins_over_http_status():
    client, _ = client_with(FakeResponse(401, {"errors": [{"message": "Invalid access token"}]}))
    with pytest.raises(EbayGraphQLResponseError) as exc_info:
        client.execute("query { x }")
    assert exc_info.value.status_code == 401


def test_http_error_without_json():
    client, _ = client_with(FakeResponse(503, None, text="Service Unavailable"))
    with pytest.raises(EbayGraphQLTransportError) as exc_info:
        client.execute("query { x }")
    assert exc_info.value.status_code == 503
    assert exc_info.value.body == "Service Unavailable"


def test_http_429():
    client, _ = client_with(FakeResponse(429, None, text=""))
    with pytest.raises(EbayGraphQLRateLimitError):
        client.execute("query { x }")


def test_missing_data_raises():
    client, _ = client_with(FakeResponse(200, {"data": None}))
    with pytest.raises(EbayGraphQLTransportError):
        client.execute("query { x }")


def test_network_error_is_wrapped_without_token():
    client, _ = client_with(requests.ConnectionError("boom"))
    with pytest.raises(EbayGraphQLTransportError) as exc_info:
        client.execute("query { x }")
    assert TOKEN not in str(exc_info.value)


def test_call_budget_blocks_before_sending():
    budget = CallBudget(1)
    client, session = client_with(FakeResponse(200, {"data": {}}), call_budget=budget)
    client.execute("query { x }")
    with pytest.raises(CallBudgetExceeded):
        client.execute("query { x }")
    assert len(session.calls) == 1
    assert budget.remaining == 0


def test_repr_hides_token():
    client, _ = client_with()
    assert TOKEN not in repr(client)
