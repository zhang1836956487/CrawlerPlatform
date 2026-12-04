"""Scrapy item pipelines for Pydantic contract validation, normalization, and PG persistence."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from scrapy import Spider
from scrapy.exceptions import DropItem

from crawler_platform.db.repository import WatchRepository
from crawler_platform.db.session import get_session_factory
from crawler_platform.domain.normalizer import normalize_watch_item
from crawler_platform.domain.schemas import RawWatchItem
from crawler_platform.logging import get_logger

logger = get_logger(__name__)


class ContractValidationPipeline:
    """Validates every scraped dict against the strict RawWatchItem Pydantic v2 contract."""

    def process_item(self, item: dict[str, Any] | RawWatchItem, spider: Spider) -> RawWatchItem:
        if isinstance(item, RawWatchItem):
            return item
        try:
            return RawWatchItem.model_validate(item)
        except ValidationError as exc:
            logger.warning(
                "item_contract_validation_failed",
                spider=spider.name,
                errors=exc.errors(),
            )
            raise DropItem(f"Contract validation failed: {exc.error_count()} errors") from exc


class NormalizationAndPersistencePipeline:
    """Normalizes validated watch items and executes transactional 3-layer PostgreSQL upserts."""

    def __init__(self) -> None:
        self._session_factory = get_session_factory()

    def process_item(self, item: RawWatchItem, spider: Spider) -> dict[str, Any]:
        normalized = normalize_watch_item(item)
        raw_payload = item.raw_payload or item.model_dump(mode="json")

        session = self._session_factory()
        try:
            repo = WatchRepository(session)
            result = repo.upsert_listing(normalized=normalized, raw_payload=raw_payload)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        crawler = getattr(spider, "crawler", None)
        if crawler and crawler.stats:
            crawler.stats.inc_value("cp/items_persisted", 1)
            if result.events:
                crawler.stats.inc_value("cp/events_emitted", len(result.events))
                for evt in result.events:
                    crawler.stats.inc_value(f"cp/event/{evt.event_type.value}", 1)

        logger.info(
            "watch_listing_persisted",
            spider=spider.name,
            source=normalized.source,
            external_id=normalized.external_id,
            brand=normalized.brand,
            reference_no=normalized.reference_no,
            price=str(normalized.price_amount) if normalized.price_amount is not None else None,
            created=result.created,
            events=[e.event_type.value for e in result.events],
        )
        return normalized.model_dump(mode="json")
