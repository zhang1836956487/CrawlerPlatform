"""Integration tests for 3-layer idempotent repository using in-memory SQLite."""

from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from crawler_platform.db.models import Base, ListingEvent, RawSnapshot, WatchListing
from crawler_platform.db.repository import WatchRepository
from crawler_platform.domain.normalizer import normalize_watch_item
from crawler_platform.domain.schemas import EventType, ListingStatus, RawWatchItem


def _make_session() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def test_idempotent_upsert_and_event_lifecycle() -> None:
    session = _make_session()
    repo = WatchRepository(session)

    # 1. First insert -> creates listing, snapshot, and LISTED event
    raw1 = RawWatchItem(
        source="nashville_watch",
        external_id="999",
        product_url="https://nashvillewatch.com/product/999/",
        title="Omega Speedmaster 310.30.42.50.01.001 2024",
        raw_price=Decimal("6800.00"),
        status=ListingStatus.AVAILABLE,
        raw_payload={"id": 999, "price": "680000"},
    )
    res1 = repo.upsert_listing(normalize_watch_item(raw1), raw1.raw_payload)
    assert res1.created is True
    assert res1.snapshot_written is True
    assert [e.event_type for e in res1.events] == [EventType.LISTED]

    # 2. Identical re-crawl -> idempotent, NO new snapshot, NO new event
    res2 = repo.upsert_listing(normalize_watch_item(raw1), raw1.raw_payload)
    assert res2.created is False
    assert res2.snapshot_written is False
    assert res2.events == []

    # 3. Price drop -> updates listing, writes new snapshot, emits PRICE_DROP
    raw2 = raw1.model_copy(
        update={
            "raw_price": Decimal("6400.00"),
            "raw_payload": {"id": 999, "price": "640000"},
        }
    )
    res3 = repo.upsert_listing(normalize_watch_item(raw2), raw2.raw_payload)
    assert res3.created is False
    assert res3.snapshot_written is True
    assert [e.event_type for e in res3.events] == [EventType.PRICE_DROP]

    assert len(session.execute(select(WatchListing)).scalars().all()) == 1
    assert len(session.execute(select(RawSnapshot)).scalars().all()) == 2
    assert len(session.execute(select(ListingEvent)).scalars().all()) == 2
    session.close()
