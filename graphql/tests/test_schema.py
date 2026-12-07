"""Validates the query files against eBay's schema.

The schema is not committed. Point EBAY_GRAPHQL_SCHEMA to a local copy of the
.graphqls file; without it these tests are skipped.
"""

import os
from pathlib import Path

import pytest

from conftest import make_commitment
from ebaygraphql import build_first_page_input, build_next_page_input, seller_item_commitments_query

graphql = pytest.importorskip("graphql")

SCHEMA_ENV = "EBAY_GRAPHQL_SCHEMA"


@pytest.fixture(scope="module")
def schema():
    path = os.environ.get(SCHEMA_ENV)
    if not path:
        pytest.skip(f"{SCHEMA_ENV} not set")
    return graphql.build_schema(Path(path).read_text(encoding="utf-8"))


def _validate(schema, variables):
    document = graphql.parse(seller_item_commitments_query())
    errors = graphql.validate(schema, document)
    assert errors == [], errors
    operation = document.definitions[0]
    coerced = graphql.execution.values.get_variable_values(schema, operation.variable_definitions, variables)
    assert not isinstance(coerced, list), coerced  # a list means coercion errors


def test_query_is_valid_against_schema(schema):
    document = graphql.parse(seller_item_commitments_query())
    assert graphql.validate(schema, document) == []


def test_first_page_input_matches_schema(schema):
    from datetime import datetime, timezone

    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 2, tzinfo=timezone.utc)
    _validate(schema, {"input": build_first_page_input(start, end, listing_id="1")})


def test_next_page_input_matches_schema(schema):
    _validate(schema, {"input": build_next_page_input("CURSOR", 50)})


def test_fixture_matches_query_selection(schema):
    # Run the query against the schema with a resolver that returns our fixture, so the
    # fixture uses exactly the shape the query asks for (catches typos in test data).
    commitment = make_commitment()

    root = {
        "itemCommitments": {
            "sellerItemCommitments": lambda info, **kwargs: {
                "itemCommitments": [commitment],
                "pagination": {"nextCursor": None, "previousCursor": None},
            }
        }
    }

    def field_resolver(source, info, **kwargs):
        value = source.get(info.field_name) if isinstance(source, dict) else None
        return value(info, **kwargs) if callable(value) else value

    def type_resolver(value, _info, _abstract_type):
        return value["__typename"]

    result = graphql.graphql_sync(
        schema,
        seller_item_commitments_query(),
        root_value=root,
        variable_values={"input": build_next_page_input("CURSOR")},
        field_resolver=field_resolver,
        type_resolver=type_resolver,
    )
    assert result.errors is None, result.errors
    returned = result.data["itemCommitments"]["sellerItemCommitments"]["itemCommitments"][0]
    assert returned["itemCommitmentId"] == commitment["itemCommitmentId"]
