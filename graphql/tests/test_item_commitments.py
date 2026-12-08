from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from conftest import FakeResponse, FakeSession, make_commitment, page_body
from ebaygraphql import (
    EbayGraphQLClient,
    EbayGraphQLError,
    build_first_page_input,
    iter_seller_item_commitments,
)

START = datetime(2026, 12, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 2, tzinfo=timezone.utc)


def run(pages, **kwargs):
    session = FakeSession([FakeResponse(200, body) for body in pages])
    client = EbayGraphQLClient("fake-test-token", session=session)
    return list(iter_seller_item_commitments(client, START, END, **kwargs)), session


def test_first_page_input_defaults_select_active_and_locked():
    input_ = build_first_page_input(START, END)
    first = input_["itemCommitmentsFirstPage"]
    assert first["maxPageSize"] == 100
    assert first["filter"]["filter"] == {
        "includeAbandoned": False,
        "includeActive": True,
        "includeCancelled": False,
        "includeCompleted": False,
        "includeLocked": True,
    }
    assert first["filter"]["dateRange"] == {
        "dateTimeRange": {"startDateTime": "2026-12-01T00:00:00.000Z", "endDateTime": "2026-12-02T00:00:00.000Z"},
        "dateType": "UPDATED",
    }
    assert first["filter"]["sort"] == {"sortField": "UPDATED_AT", "sortOrder": "ASC"}


def test_first_page_input_converts_to_utc_and_sets_listing():
    cet = timezone(timedelta(hours=1))
    input_ = build_first_page_input(datetime(2026, 12, 1, 1, 0, tzinfo=cet), END, listing_id="123")
    flt = input_["itemCommitmentsFirstPage"]["filter"]
    assert flt["dateRange"]["dateTimeRange"]["startDateTime"] == "2026-12-01T00:00:00.000Z"
    assert flt["filter"]["listingId"] == "123"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start": datetime(2026, 12, 1), "end": END},
        {"start": END, "end": START},
        {"start": START, "end": END, "page_size": 0},
        {"start": START, "end": END, "page_size": 101},
        {"start": START, "end": END, "date_type": "SOLD"},
        {"start": START, "end": END, "sort_order": "UP"},
    ],
)
def test_first_page_input_rejects_invalid_values(kwargs):
    with pytest.raises(ValueError):
        build_first_page_input(**kwargs)


def test_pagination_follows_next_cursor():
    pages = [
        page_body([make_commitment("IC-1"), make_commitment("IC-2")], next_cursor="CUR-2"),
        page_body([make_commitment("IC-3")], next_cursor=""),
    ]
    commitments, session = run(pages, page_size=2)

    assert [c.item_commitment_id for c in commitments] == ["IC-1", "IC-2", "IC-3"]
    assert len(session.calls) == 2
    first_vars = session.calls[0]["json"]["variables"]["input"]
    assert "itemCommitmentsFirstPage" in first_vars and "itemCommitmentsPage" not in first_vars
    assert session.calls[1]["json"]["variables"]["input"] == {
        "itemCommitmentsPage": {"maxPageSize": 2, "pageCursor": "CUR-2"}
    }
    assert session.calls[0]["json"]["operationName"] == "SellerItemCommitments"


def test_null_cursor_ends_and_empty_page_is_fine():
    commitments, session = run([page_body([], next_cursor=None)])
    assert commitments == []
    assert len(session.calls) == 1


def test_repeated_cursor_raises():
    pages = [page_body([], next_cursor="SAME"), page_body([], next_cursor="SAME")]
    with pytest.raises(EbayGraphQLError):
        run(pages)


def test_max_pages_raises_when_more_pages_exist():
    with pytest.raises(EbayGraphQLError):
        run([page_body([make_commitment()], next_cursor="CUR-2")], max_pages=1)


def test_errors_on_second_page_propagate():
    session = FakeSession(
        [
            FakeResponse(200, page_body([make_commitment()], next_cursor="CUR-2")),
            FakeResponse(200, {"data": None, "errors": [{"message": "internal error"}]}),
        ]
    )
    client = EbayGraphQLClient("fake-test-token", session=session)
    iterator = iter_seller_item_commitments(client, START, END)
    assert next(iterator).item_commitment_id == "IC-1"
    with pytest.raises(EbayGraphQLError):
        next(iterator)


def test_unexpected_shape_raises():
    session = FakeSession([FakeResponse(200, {"data": {"itemCommitments": None}})])
    client = EbayGraphQLClient("fake-test-token", session=session)
    with pytest.raises(EbayGraphQLError):
        list(iter_seller_item_commitments(client, START, END))


def test_marketplace_filter_is_optional():
    pages = [page_body([make_commitment("DE"), make_commitment("AT", marketplace="EBAY_AT")])]
    all_commitments, _ = run(pages)
    assert [c.item_commitment_id for c in all_commitments] == ["DE", "AT"]
    de_only, _ = run(pages, marketplace="EBAY_DE")
    assert [c.item_commitment_id for c in de_only] == ["DE"]


def test_unpaid_auction_is_detected():
    [c], _ = run([page_body([make_commitment()])])
    assert c.is_active and c.is_unpaid and c.is_auction and c.reserves_stock
    assert c.listing_id == "100000000001"
    assert c.line_item.item.variation_id is None
    assert c.sku == "SKU-SELLER"
    assert c.totals.committed_total.original.value == Decimal("19.99")
    assert c.created_at.tzinfo is not None


@pytest.mark.parametrize(
    "kwargs, unpaid, reserves",
    [
        ({"funding": "PaymentsCompleted"}, False, True),
        ({"funding": "PaymentsInProgress"}, True, True),
        ({"funding": "PaymentsFailure"}, True, True),
        ({"state": "ItemCommitmentLocked"}, False, True),
        ({"state": "ItemCommitmentCompleted"}, False, False),
        ({"state": "ItemCommitmentCancelled"}, False, False),
        ({"state": "ItemCommitmentAbandoned"}, False, False),
    ],
)
def test_state_helpers(kwargs, unpaid, reserves):
    [c], _ = run([page_body([make_commitment(**kwargs)])])
    assert c.is_unpaid is unpaid
    assert c.reserves_stock is reserves


def test_buy_it_now_and_variation():
    [c], _ = run([page_body([make_commitment(flow="PurchaseFlowBuyItNow", rest_ref="v1|200|300")])])
    assert not c.is_auction
    assert c.listing_id == "200"
    assert c.line_item.item.variation_id == "300"


def test_unknown_rest_reference_format():
    [c], _ = run([page_body([make_commitment(rest_ref="something-else")])])
    assert c.listing_id is None
