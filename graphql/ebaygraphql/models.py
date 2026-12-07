"""Pydantic models for the fields selected in queries/seller_item_commitments.graphql.

Only fields that the query selects are modelled. Field names follow the eBay schema
(camelCase aliases); Python attributes are snake_case.
"""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

# __typename values from the eBay schema
STATE_ACTIVE = "ItemCommitmentActive"
STATE_LOCKED = "ItemCommitmentLocked"
STATE_COMPLETED = "ItemCommitmentCompleted"
STATE_CANCELLED = "ItemCommitmentCancelled"
STATE_ABANDONED = "ItemCommitmentAbandoned"

PAYMENTS_COMPLETED = "PaymentsCompleted"
PAYMENTS_NOT_STARTED = "PaymentsNotStarted"
PAYMENTS_IN_PROGRESS = "PaymentsInProgress"
PAYMENTS_FAILURE = "PaymentsFailure"

PURCHASE_FLOW_AUCTION = "PurchaseFlowAuction"


class _Model(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore", frozen=True)


class Labeled(_Model):
    typename: str = Field(alias="__typename")
    label: Optional[str] = None


class ItemCommitmentState(Labeled):
    funding_state: Optional[Labeled] = Field(default=None, alias="fundingState")


class Amount(_Model):
    value: Decimal
    currency: Optional[str] = None


class AmountSet(_Model):
    original: Amount


class ItemCommitmentTotals(_Model):
    committed_total: AmountSet = Field(alias="committedTotal")


class ItemSku(_Model):
    seller_sku: Optional[str] = Field(default=None, alias="sellerSku")


class Item(_Model):
    item_id: str = Field(alias="itemId")
    item_id_rest_reference: Optional[str] = Field(default=None, alias="itemIdRestReference")
    sku: Optional[str] = None

    def _rest_reference_parts(self) -> Optional[List[str]]:
        # Schema: "v1|<listingId>|<variationId>" (multi-SKU) or "v1|<listingId>|0" (single SKU)
        if not self.item_id_rest_reference:
            return None
        parts = self.item_id_rest_reference.split("|")
        if len(parts) != 3 or parts[0] != "v1":
            return None
        return parts

    @property
    def listing_id(self) -> Optional[str]:
        parts = self._rest_reference_parts()
        return parts[1] if parts else None

    @property
    def variation_id(self) -> Optional[str]:
        """None for single-SKU listings (variation id ``0``) and unknown formats."""
        parts = self._rest_reference_parts()
        if not parts or parts[2] == "0":
            return None
        return parts[2]


class ContractListingItem(_Model):
    quantity: int
    item: Item
    item_sku: Optional[ItemSku] = Field(default=None, alias="itemSku")
    purchase_flow: Optional[Labeled] = Field(default=None, alias="purchaseFlow")


class ItemCommitment(_Model):
    item_commitment_id: str = Field(alias="itemCommitmentId")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    committed_marketplace: str = Field(alias="committedMarketplace")
    line_item: ContractListingItem = Field(alias="lineItem")
    state: ItemCommitmentState
    totals: ItemCommitmentTotals

    @property
    def is_active(self) -> bool:
        return self.state.typename == STATE_ACTIVE

    @property
    def is_locked(self) -> bool:
        """Checkout in progress (validation, payment authorization, internal processing)."""
        return self.state.typename == STATE_LOCKED

    @property
    def reserves_stock(self) -> bool:
        """Active and locked commitments count against stock."""
        return self.is_active or self.is_locked

    @property
    def is_unpaid(self) -> bool:
        """Active commitment whose funding state is not ``PaymentsCompleted``.

        Locked commitments are reported by ``is_locked``; they are not counted here.
        """
        if not self.is_active:
            return False
        funding = self.state.funding_state
        return funding is None or funding.typename != PAYMENTS_COMPLETED

    @property
    def is_auction(self) -> bool:
        flow = self.line_item.purchase_flow
        return flow is not None and flow.typename == PURCHASE_FLOW_AUCTION

    @property
    def listing_id(self) -> Optional[str]:
        return self.line_item.item.listing_id

    @property
    def sku(self) -> Optional[str]:
        """Seller SKU, falling back to the item's SKU."""
        if self.line_item.item_sku and self.line_item.item_sku.seller_sku:
            return self.line_item.item_sku.seller_sku
        return self.line_item.item.sku


class Pagination(_Model):
    next_cursor: Optional[str] = Field(default=None, alias="nextCursor")
    previous_cursor: Optional[str] = Field(default=None, alias="previousCursor")


class PaginatedItemCommitments(_Model):
    item_commitments: List[ItemCommitment] = Field(alias="itemCommitments")
    pagination: Pagination
