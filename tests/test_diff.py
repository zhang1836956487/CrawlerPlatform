"""Unit tests for price & stock change detection."""

from decimal import Decimal

from crawler_platform.domain.diff import detect_changes
from crawler_platform.domain.schemas import EventType, ListingStatus, NormalizedWatch


def _make_watch(price: Decimal | None, status: ListingStatus) -> NormalizedWatch:
    return NormalizedWatch(
        source="nashville_watch",
        external_id="100044",
        product_url="https://nashvillewatch.com/product/sample/",
        title="Rolex Daytona 116500LN",
        brand="Rolex",
        price_amount=price,
        status=status,
        payload_hash="a" * 64,
    )


def test_detect_initial_listing() -> None:
    events = detect_changes(
        existing_price=None,
        existing_status=None,
        incoming=_make_watch(Decimal("28500.00"), ListingStatus.AVAILABLE),
    )
    assert len(events) == 1
    assert events[0].event_type == EventType.LISTED
    assert events[0].new_price == Decimal("28500.00")


def test_detect_price_drop() -> None:
    events = detect_changes(
        existing_price=Decimal("28500.00"),
        existing_status=ListingStatus.AVAILABLE,
        incoming=_make_watch(Decimal("27000.00"), ListingStatus.AVAILABLE),
    )
    assert len(events) == 1
    assert events[0].event_type == EventType.PRICE_DROP
    assert events[0].price_delta == Decimal("-1500.00")


def test_detect_sold_out_and_relisted() -> None:
    sold_events = detect_changes(
        existing_price=Decimal("27000.00"),
        existing_status=ListingStatus.AVAILABLE,
        incoming=_make_watch(Decimal("27000.00"), ListingStatus.SOLD),
    )
    assert [e.event_type for e in sold_events] == [EventType.SOLD_OUT]

    relist_events = detect_changes(
        existing_price=Decimal("27000.00"),
        existing_status=ListingStatus.SOLD,
        incoming=_make_watch(Decimal("27500.00"), ListingStatus.AVAILABLE),
    )
    assert [e.event_type for e in relist_events] == [EventType.RELISTED, EventType.PRICE_UP]
