"""Pure change-detection logic for price movements and stock status transitions."""

from decimal import Decimal

from crawler_platform.domain.schemas import (
    ChangeEvent,
    EventType,
    ListingStatus,
    NormalizedWatch,
)


def detect_changes(
    *,
    existing_price: Decimal | None,
    existing_status: ListingStatus | None,
    incoming: NormalizedWatch,
) -> list[ChangeEvent]:
    """Compare previous persisted state with incoming normalized listing.

    Returns a list of immutable domain events (may be empty if unchanged).
    """
    if existing_status is None:
        return [
            ChangeEvent(
                event_type=EventType.LISTED,
                old_price=None,
                new_price=incoming.price_amount,
                price_delta=None,
                old_status=None,
                new_status=incoming.status,
                details={"title": incoming.title, "brand": incoming.brand},
            )
        ]

    events: list[ChangeEvent] = []

    # 1. Status transitions
    if existing_status == ListingStatus.AVAILABLE and incoming.status == ListingStatus.SOLD:
        events.append(
            ChangeEvent(
                event_type=EventType.SOLD_OUT,
                old_price=existing_price,
                new_price=incoming.price_amount,
                old_status=existing_status,
                new_status=incoming.status,
                details={"title": incoming.title},
            )
        )
    elif existing_status in (ListingStatus.SOLD, ListingStatus.MISSING) and (
        incoming.status == ListingStatus.AVAILABLE
    ):
        events.append(
            ChangeEvent(
                event_type=EventType.RELISTED,
                old_price=existing_price,
                new_price=incoming.price_amount,
                old_status=existing_status,
                new_status=incoming.status,
                details={"title": incoming.title},
            )
        )

    # 2. Price changes (only when both old and new prices are known)
    if (
        existing_price is not None
        and incoming.price_amount is not None
        and existing_price != incoming.price_amount
    ):
        delta = incoming.price_amount - existing_price
        event_type = EventType.PRICE_DROP if delta < 0 else EventType.PRICE_UP
        pct = (delta / existing_price * Decimal("100")).quantize(Decimal("0.01"))
        events.append(
            ChangeEvent(
                event_type=event_type,
                old_price=existing_price,
                new_price=incoming.price_amount,
                price_delta=delta,
                old_status=existing_status,
                new_status=incoming.status,
                details={"change_pct": float(pct), "currency": incoming.currency},
            )
        )

    return events
