"""Seller item commitments (replacement for Trading GetOrders / GetItemTransactions).

Unpaid purchases, auctions included, are returned as active item commitments.
"""

from datetime import datetime, timezone
from functools import lru_cache
from importlib import resources
from typing import Any, Dict, Iterator, Optional

from .client import EbayGraphQLClient, EbayGraphQLError
from .models import ItemCommitment, PaginatedItemCommitments

# The schema documents 200 as maximum, but the API rejects more than 100
# ("PageSize must be between 1 and 100", HTTP 200 with errors, seen 2026-12-08).
MAX_PAGE_SIZE = 100
DATE_TYPES = ("CREATED", "UPDATED")
SORT_FIELDS = ("CREATED_AT", "UPDATED_AT")
SORT_ORDERS = ("ASC", "DESC")


@lru_cache(maxsize=None)
def load_query(name: str) -> str:
    return resources.files("ebaygraphql").joinpath("queries", f"{name}.graphql").read_text(encoding="utf-8")


def seller_item_commitments_query() -> str:
    return load_query("seller_item_commitments")


def _to_utc_iso(value: datetime, name: str) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _check_page_size(page_size: int) -> None:
    if not 1 <= page_size <= MAX_PAGE_SIZE:
        raise ValueError(f"page_size must be between 1 and {MAX_PAGE_SIZE}")


def build_first_page_input(
    start: datetime,
    end: datetime,
    *,
    date_type: str = "UPDATED",
    include_active: bool = True,
    include_locked: bool = True,
    include_completed: bool = False,
    include_cancelled: bool = False,
    include_abandoned: bool = False,
    listing_id: Optional[str] = None,
    sort_field: str = "UPDATED_AT",
    sort_order: str = "ASC",
    page_size: int = MAX_PAGE_SIZE,
) -> Dict[str, Any]:
    """Build ``ItemCommitmentsInput`` for the first page.

    Defaults select what reserves stock: active (paid or unpaid) and locked commitments.
    """
    if date_type not in DATE_TYPES:
        raise ValueError(f"date_type must be one of {DATE_TYPES}")
    if sort_field not in SORT_FIELDS:
        raise ValueError(f"sort_field must be one of {SORT_FIELDS}")
    if sort_order not in SORT_ORDERS:
        raise ValueError(f"sort_order must be one of {SORT_ORDERS}")
    start_iso = _to_utc_iso(start, "start")
    end_iso = _to_utc_iso(end, "end")
    if end < start:
        raise ValueError("end must not be before start")
    _check_page_size(page_size)

    state_filter: Dict[str, Any] = {
        "includeAbandoned": include_abandoned,
        "includeActive": include_active,
        "includeCancelled": include_cancelled,
        "includeCompleted": include_completed,
        "includeLocked": include_locked,
    }
    if listing_id is not None:
        state_filter["listingId"] = listing_id

    return {
        "itemCommitmentsFirstPage": {
            "filter": {
                "dateRange": {
                    "dateTimeRange": {
                        "startDateTime": start_iso,
                        "endDateTime": end_iso,
                    },
                    "dateType": date_type,
                },
                "filter": state_filter,
                "sort": {"sortField": sort_field, "sortOrder": sort_order},
            },
            "maxPageSize": page_size,
        }
    }


def build_next_page_input(cursor: str, page_size: int = MAX_PAGE_SIZE) -> Dict[str, Any]:
    _check_page_size(page_size)
    return {"itemCommitmentsPage": {"maxPageSize": page_size, "pageCursor": cursor}}


def fetch_seller_item_commitments_page(
    client: EbayGraphQLClient, input_: Dict[str, Any]
) -> PaginatedItemCommitments:
    data = client.execute(
        seller_item_commitments_query(),
        variables={"input": input_},
        operation_name="SellerItemCommitments",
    )
    try:
        page = data["itemCommitments"]["sellerItemCommitments"]
    except (KeyError, TypeError) as exc:
        raise EbayGraphQLError("unexpected response shape for sellerItemCommitments") from exc
    return PaginatedItemCommitments.model_validate(page)


def iter_seller_item_commitments(
    client: EbayGraphQLClient,
    start: datetime,
    end: datetime,
    *,
    page_size: int = MAX_PAGE_SIZE,
    max_pages: Optional[int] = None,
    marketplace: Optional[str] = None,
    **filters: Any,
) -> Iterator[ItemCommitment]:
    """Yield the seller's item commitments in [start, end], following ``nextCursor``.

    ``filters`` are passed to ``build_first_page_input`` (date_type, include_*, listing_id,
    sort_field, sort_order). Each page is one API call; ``max_pages`` caps the calls.
    ``marketplace`` keeps only commitments with that ``committedMarketplace``. It is off by
    default because a buyer on another marketplace can buy a listing and still uses up its stock.
    """
    if max_pages is not None and max_pages < 1:
        raise ValueError("max_pages must be at least 1")

    input_ = build_first_page_input(start, end, page_size=page_size, **filters)
    seen_cursors = set()
    pages = 0
    while True:
        page = fetch_seller_item_commitments_page(client, input_)
        pages += 1
        for commitment in page.item_commitments:
            if marketplace is None or commitment.committed_marketplace == marketplace:
                yield commitment

        cursor = page.pagination.next_cursor
        if not cursor:
            return
        if cursor in seen_cursors:
            raise EbayGraphQLError("eBay returned a page cursor twice; stopping to avoid a loop")
        if max_pages is not None and pages >= max_pages:
            raise EbayGraphQLError(f"more pages available after max_pages={max_pages}")
        seen_cursors.add(cursor)
        input_ = build_next_page_input(cursor, page_size)
