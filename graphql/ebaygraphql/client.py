"""Minimal client for the eBay GraphQL API.

The client never refreshes OAuth tokens itself. Pass either a token string or a
callable that returns a valid user access token (e.g. the caller's own refresh logic).
"""

from typing import Any, Callable, Dict, List, Mapping, Optional, Union

import requests

ENDPOINT = "https://graphqlapi.ebay.com/graphql"
DEFAULT_MARKETPLACE_ID = "EBAY_DE"
DEFAULT_TIMEOUT = 30.0

TokenSource = Union[str, Callable[[], str]]


class EbayGraphQLError(Exception):
    """Base class for all errors raised by this package."""


class EbayGraphQLResponseError(EbayGraphQLError):
    """The response carried a non-empty ``errors`` array (also raised on HTTP 200)."""

    def __init__(self, errors: List[Dict[str, Any]], data: Any = None, status_code: Optional[int] = None):
        self.errors = errors
        self.data = data
        self.status_code = status_code
        messages = "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errors)
        super().__init__(f"eBay GraphQL returned {len(errors)} error(s) (HTTP {status_code}): {messages}")


class EbayGraphQLTransportError(EbayGraphQLError):
    """Network failure, non-2xx status without GraphQL errors, or a body that is not valid JSON."""

    def __init__(self, message: str, status_code: Optional[int] = None, body: Optional[str] = None):
        self.status_code = status_code
        self.body = body
        super().__init__(message)


class EbayGraphQLRateLimitError(EbayGraphQLTransportError):
    """eBay answered with HTTP 429."""


class CallBudgetExceeded(EbayGraphQLError):
    """The local call budget is used up; no request was sent."""


class CallBudget:
    """Counts calls and refuses to go over ``max_calls``.

    eBay allows 5,000 itemCommitments calls per day. This in-memory counter only covers
    one process; subclass it and override ``consume`` to keep the count in a shared store.
    """

    def __init__(self, max_calls: int):
        if max_calls < 0:
            raise ValueError("max_calls must not be negative")
        self.max_calls = max_calls
        self.used = 0

    @property
    def remaining(self) -> int:
        return self.max_calls - self.used

    def consume(self) -> None:
        if self.used >= self.max_calls:
            raise CallBudgetExceeded(f"call budget of {self.max_calls} used up")
        self.used += 1


class EbayGraphQLClient:
    def __init__(
        self,
        token: TokenSource,
        marketplace_id: str = DEFAULT_MARKETPLACE_ID,
        endpoint: str = ENDPOINT,
        session: Optional[requests.Session] = None,
        timeout: float = DEFAULT_TIMEOUT,
        call_budget: Optional[CallBudget] = None,
    ):
        self._token = token
        self.marketplace_id = marketplace_id
        self.endpoint = endpoint
        self.session = session if session is not None else requests.Session()
        self.timeout = timeout
        self.call_budget = call_budget

    def __repr__(self) -> str:  # never show the token
        return f"EbayGraphQLClient(endpoint={self.endpoint!r}, marketplace_id={self.marketplace_id!r})"

    def _access_token(self) -> str:
        token = self._token() if callable(self._token) else self._token
        if not token:
            raise EbayGraphQLError("no eBay access token available")
        return token

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token()}",
            "X-EBAY-C-MARKETPLACE-ID": self.marketplace_id,
            "Content-Type": "application/json",
        }

    def execute(
        self,
        query: str,
        variables: Optional[Mapping[str, Any]] = None,
        operation_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send one POST request and return the ``data`` object.

        Raises ``EbayGraphQLResponseError`` whenever ``errors`` is non-empty, even with HTTP 200
        and even if partial ``data`` is present (available on the exception).
        """
        payload: Dict[str, Any] = {"query": query}
        if variables is not None:
            payload["variables"] = dict(variables)
        if operation_name is not None:
            payload["operationName"] = operation_name

        headers = self._headers()
        if self.call_budget is not None:
            self.call_budget.consume()

        try:
            response = self.session.post(self.endpoint, json=payload, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise EbayGraphQLTransportError(f"request to eBay GraphQL failed: {exc.__class__.__name__}") from exc

        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None

        if isinstance(body, dict) and body.get("errors"):
            raise EbayGraphQLResponseError(body["errors"], data=body.get("data"), status_code=status)

        if status == 429:
            raise EbayGraphQLRateLimitError("eBay GraphQL rate limit reached (HTTP 429)", status, _snippet(response))
        if not 200 <= status < 300:
            raise EbayGraphQLTransportError(f"eBay GraphQL returned HTTP {status}", status, _snippet(response))
        if not isinstance(body, dict):
            raise EbayGraphQLTransportError("eBay GraphQL response is not a JSON object", status, _snippet(response))

        data = body.get("data")
        if not isinstance(data, dict):
            raise EbayGraphQLTransportError("eBay GraphQL response has no data", status, _snippet(response))
        return data


def _snippet(response: requests.Response, limit: int = 500) -> str:
    try:
        return response.text[:limit]
    except Exception:  # pragma: no cover - defensive
        return ""
