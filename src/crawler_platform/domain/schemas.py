"""Pydantic v2 data contracts for raw ingestion, normalized listings, and change events."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ListingStatus(StrEnum):
    """Canonical stock status across heterogeneous watch dealers."""

    AVAILABLE = "available"
    SOLD = "sold"
    MISSING = "missing"


class EventType(StrEnum):
    """Price and availability transition events."""

    LISTED = "LISTED"
    PRICE_DROP = "PRICE_DROP"
    PRICE_UP = "PRICE_UP"
    SOLD_OUT = "SOLD_OUT"
    RELISTED = "RELISTED"


class RawWatchItem(BaseModel):
    """Strict ingestion contract emitted by every site spider."""

    model_config = ConfigDict(str_strip_whitespace=True)

    source: str = Field(min_length=2, max_length=64)
    external_id: str = Field(min_length=1, max_length=128)
    product_url: str = Field(min_length=8)
    title: str = Field(min_length=2, max_length=512)

    raw_brand: str | None = None
    raw_price: str | int | float | Decimal | None = None
    currency: str = Field(default="USD", min_length=3, max_length=8)
    status: ListingStatus = ListingStatus.AVAILABLE
    description: str | None = None

    primary_image_url: str | None = None
    image_urls: list[str] = Field(default_factory=list)
    source_modified_at: datetime | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, v: str) -> str:
        return v.upper()

    @field_validator("image_urls")
    @classmethod
    def deduplicate_images(cls, v: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for url in v:
            cleaned = url.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
        return result


class NormalizedWatch(BaseModel):
    """Canonical luxury watch record persisted in Layer 2 (watch_listings)."""

    source: str
    external_id: str
    product_url: str
    title: str

    brand: str
    brand_zh: str | None = None
    series: str | None = None
    reference_no: str | None = None

    case_size_mm: int | None = None
    production_year: int | None = None
    condition: str | None = None
    has_box_papers: bool | None = None

    price_amount: Decimal | None = None
    currency: str = "USD"
    status: ListingStatus = ListingStatus.AVAILABLE

    primary_image_url: str | None = None
    image_urls: list[str] = Field(default_factory=list)
    payload_hash: str
    source_modified_at: datetime | None = None


class ChangeEvent(BaseModel):
    """Domain event emitted when a watch is listed or changes price/status."""

    event_type: EventType
    old_price: Decimal | None = None
    new_price: Decimal | None = None
    price_delta: Decimal | None = None
    old_status: ListingStatus | None = None
    new_status: ListingStatus | None = None
    details: dict[str, Any] = Field(default_factory=dict)
