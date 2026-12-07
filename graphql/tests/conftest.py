import json
from typing import Any, Dict, List, Optional

import pytest


class FakeResponse:
    def __init__(self, status_code: int = 200, body: Any = None, text: Optional[str] = None):
        self.status_code = status_code
        self._body = body
        self.text = text if text is not None else (json.dumps(body) if body is not None else "")

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("no JSON body")
        return self._body


class FakeSession:
    """Stands in for requests.Session: returns queued responses and records each call."""

    def __init__(self, responses: List[Any]):
        self._responses = list(responses)
        self.calls: List[Dict[str, Any]] = []

    def post(self, url: str, json: Any = None, headers: Any = None, timeout: Any = None) -> FakeResponse:
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_commitment(
    commitment_id: str = "IC-1",
    state: str = "ItemCommitmentActive",
    funding: Optional[str] = "PaymentsNotStarted",
    flow: Optional[str] = "PurchaseFlowAuction",
    rest_ref: Optional[str] = "v1|100000000001|0",
    marketplace: str = "EBAY_DE",
    quantity: int = 1,
) -> Dict[str, Any]:
    state_obj: Dict[str, Any] = {"__typename": state, "label": state.replace("ItemCommitment", "")}
    if state == "ItemCommitmentActive" and funding is not None:
        state_obj["fundingState"] = {"__typename": funding, "label": funding}
    return {
        "itemCommitmentId": commitment_id,
        "createdAt": "2026-12-01T10:00:00.000Z",
        "updatedAt": "2026-12-01T10:05:00.000Z",
        "committedMarketplace": marketplace,
        "lineItem": {
            "quantity": quantity,
            "item": {"itemId": "ITEM-1", "itemIdRestReference": rest_ref, "sku": "SKU-ITEM"},
            "itemSku": {"sellerSku": "SKU-SELLER"},
            "purchaseFlow": {"__typename": flow, "label": "Auction"} if flow else None,
        },
        "state": state_obj,
        "totals": {"committedTotal": {"original": {"value": "19.99", "currency": "EUR"}}},
    }


def page_body(commitments: List[Dict[str, Any]], next_cursor: Optional[str] = None) -> Dict[str, Any]:
    return {
        "data": {
            "itemCommitments": {
                "sellerItemCommitments": {
                    "itemCommitments": commitments,
                    "pagination": {"nextCursor": next_cursor, "previousCursor": None},
                }
            }
        }
    }


@pytest.fixture
def fake_session_factory():
    return FakeSession
