# ebaygraphql

Hand-written client for the eBay GraphQL API (`https://graphqlapi.ebay.com/graphql`).
It replaces Trading `GetOrders` / `GetItemTransactions`, which eBay shuts down on 2027-06-30.
Unpaid purchases, auctions included, come back as **item commitments**.

Unlike the other packages in this repo, this one is not generated.

## Installation

```
pip install "git+https://github.com/Hatraco-GmbH/ebay.git@openapi2025#egg=ebaygraphql&subdirectory=graphql"
```

Requires Python >= 3.9, `requests` and `pydantic` 2.

## Usage

```python
import os
from datetime import datetime, timedelta, timezone

from ebaygraphql import CallBudget, EbayGraphQLClient, iter_seller_item_commitments

client = EbayGraphQLClient(
    token=lambda: os.environ["EBAY_USER_ACCESS_TOKEN"],  # or a callable that refreshes the token
    marketplace_id="EBAY_DE",                           # default
    call_budget=CallBudget(5000),                       # optional, see "Rate limit"
)

end = datetime.now(timezone.utc)
for commitment in iter_seller_item_commitments(client, end - timedelta(hours=1), end):
    if commitment.reserves_stock:          # active or locked
        print(commitment.listing_id, commitment.sku, commitment.line_item.quantity,
              commitment.is_unpaid, commitment.is_auction)
```

Defaults: commitments **updated** in the date range, sorted by `UPDATED_AT` ascending,
states `Active` and `Locked`, 100 per page. Other states: `include_completed=True` and the like.

The schema allows `maxPageSize` up to 200, but the API rejects anything above 100.

## Behaviour

- Every request is a `POST` with `Authorization: Bearer <token>`, `X-EBAY-C-MARKETPLACE-ID` and
  `Content-Type: application/json`.
- A non-empty `errors` array raises `EbayGraphQLResponseError`, **also on HTTP 200** and also
  when partial `data` is present (it is available on the exception).
- Other failures raise `EbayGraphQLTransportError` (`EbayGraphQLRateLimitError` for HTTP 429).
- The client does not refresh OAuth tokens. Pass a callable that returns a valid token.
- `sellerItemCommitments` needs the scope `https://api.ebay.com/oauth/api_scope/sell.commitment.read`
  (or `sell.commitment`).
- Results are not filtered by `committedMarketplace` unless you pass `marketplace="EBAY_DE"`:
  a buyer from another marketplace can still buy a listing and use up its stock.

## Rate limit

eBay allows 5,000 `itemCommitments` calls per day; each page is one call.
`CallBudget` counts calls in one process and stops before sending once the limit is reached.
To share the count between processes, subclass it and override `consume()`.

## Tests

```
pip install -e ".[test]"
pytest
```

Responses are simulated; no request reaches eBay.

The schema file is **not committed**. To check the query and its inputs against it, set
`EBAY_GRAPHQL_SCHEMA` to a local copy of the `.graphqls` file; otherwise those tests are skipped:

```
EBAY_GRAPHQL_SCHEMA=/path/to/eBay_Graph.graphqls pytest
```

Before adding a field to a `.graphql` file, look it up in the schema and run the schema tests.
There is no introspection, so a wrong field name only shows up as an error at runtime.

Never commit tokens or credentials: this repository is public.
