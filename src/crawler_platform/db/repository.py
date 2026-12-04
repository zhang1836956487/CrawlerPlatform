"""Idempotent 3-layer persistence repository for watch listings and change events."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from crawler_platform.db.models import ListingEvent, RawSnapshot, WatchListing, utc_now
from crawler_platform.domain.diff import detect_changes
from crawler_platform.domain.schemas import ChangeEvent, ListingStatus, NormalizedWatch


@dataclass(frozen=True)
class UpsertResult:
    """Outcome of an idempotent listing upsert."""

    listing_id: int
    created: bool
    snapshot_written: bool
    events: list[ChangeEvent]


class WatchRepository:
    """Encapsulates transactional 3-layer writes (Raw -> Normalized -> Events)."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert_listing(
        self,
        normalized: NormalizedWatch,
        raw_payload: dict[str, Any],
    ) -> UpsertResult:
        """Persist raw snapshot (if changed), upsert normalized listing, and emit events."""
        now = utc_now()
        stmt = select(WatchListing).where(
            WatchListing.source == normalized.source,
            WatchListing.external_id == normalized.external_id,
        )
        existing = self.session.execute(stmt).scalar_one_or_none()

        created = existing is None
        snapshot_written = False

        if existing is None:
            events = detect_changes(
                existing_price=None,
                existing_status=None,
                incoming=normalized,
            )
            listing = WatchListing(
                source=normalized.source,
                external_id=normalized.external_id,
                product_url=normalized.product_url,
                title=normalized.title,
                brand=normalized.brand,
                brand_zh=normalized.brand_zh,
                series=normalized.series,
                reference_no=normalized.reference_no,
                case_size_mm=normalized.case_size_mm,
                production_year=normalized.production_year,
                condition=normalized.condition,
                has_box_papers=normalized.has_box_papers,
                price_amount=normalized.price_amount,
                currency=normalized.currency,
                status=normalized.status.value,
                primary_image_url=normalized.primary_image_url,
                image_urls=normalized.image_urls,
                latest_payload_hash=normalized.payload_hash,
                source_modified_at=normalized.source_modified_at,
                first_seen_at=now,
                last_seen_at=now,
            )
            self.session.add(listing)
            self.session.flush()

            self.session.add(
                RawSnapshot(
                    source=normalized.source,
                    external_id=normalized.external_id,
                    payload_hash=normalized.payload_hash,
                    raw_payload=raw_payload,
                    fetched_at=now,
                )
            )
            snapshot_written = True
        else:
            listing = existing
            events = detect_changes(
                existing_price=existing.price_amount,
                existing_status=ListingStatus(existing.status),
                incoming=normalized,
            )

            if existing.latest_payload_hash != normalized.payload_hash:
                self.session.add(
                    RawSnapshot(
                        source=normalized.source,
                        external_id=normalized.external_id,
                        payload_hash=normalized.payload_hash,
                        raw_payload=raw_payload,
                        fetched_at=now,
                    )
                )
                snapshot_written = True

            existing.product_url = normalized.product_url
            existing.title = normalized.title
            existing.brand = normalized.brand
            existing.brand_zh = normalized.brand_zh
            existing.series = normalized.series
            existing.reference_no = normalized.reference_no
            existing.case_size_mm = normalized.case_size_mm
            existing.production_year = normalized.production_year
            existing.condition = normalized.condition
            existing.has_box_papers = normalized.has_box_papers
            existing.price_amount = normalized.price_amount
            existing.currency = normalized.currency
            existing.status = normalized.status.value
            existing.primary_image_url = normalized.primary_image_url
            existing.image_urls = normalized.image_urls
            existing.latest_payload_hash = normalized.payload_hash
            existing.source_modified_at = normalized.source_modified_at
            existing.last_seen_at = now

        for evt in events:
            self.session.add(
                ListingEvent(
                    listing_id=listing.id,
                    source=normalized.source,
                    event_type=evt.event_type.value,
                    old_price=evt.old_price,
                    new_price=evt.new_price,
                    price_delta=evt.price_delta,
                    old_status=evt.old_status.value if evt.old_status else None,
                    new_status=evt.new_status.value if evt.new_status else None,
                    details=evt.details,
                    detected_at=now,
                )
            )

        self.session.commit()
        return UpsertResult(
            listing_id=listing.id,
            created=created,
            snapshot_written=snapshot_written,
            events=events,
        )
