"""Prometheus metrics exporter for CrawlerPlatform."""

from __future__ import annotations

import redis
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from crawler_platform.crawler.extensions import HEARTBEAT_PREFIX
from crawler_platform.crawler.middlewares import DLQ_LIST_KEY, RETRY_ZSET_KEY
from crawler_platform.db.models import ListingEvent, WatchListing

KNOWN_SPIDERS: tuple[str, ...] = ("nashville_watch", "wind_vintage")


def render_prometheus_metrics(db: Session, redis_client: redis.Redis) -> tuple[bytes, str]:
    """Collect live PostgreSQL & Redis operational metrics in Prometheus exposition format."""
    registry = CollectorRegistry()

    listings_gauge = Gauge(
        "crawler_listings_total",
        "Total normalized watch listings by source and status",
        ["source", "status"],
        registry=registry,
    )
    events_gauge = Gauge(
        "crawler_events_total",
        "Total detected change events by event_type",
        ["event_type"],
        registry=registry,
    )
    queue_gauge = Gauge(
        "crawler_redis_queue_depth",
        "Pending items in Redis queues",
        ["queue"],
        registry=registry,
    )
    workers_gauge = Gauge(
        "crawler_active_workers",
        "Number of active Scrapy-Redis workers reporting heartbeats",
        registry=registry,
    )

    # DB aggregates
    listing_rows = db.execute(
        select(WatchListing.source, WatchListing.status, func.count(WatchListing.id)).group_by(
            WatchListing.source, WatchListing.status
        )
    ).all()
    for source, status, count in listing_rows:
        listings_gauge.labels(source=source, status=status).set(count)

    event_rows = db.execute(
        select(ListingEvent.event_type, func.count(ListingEvent.id)).group_by(
            ListingEvent.event_type
        )
    ).all()
    for event_type, count in event_rows:
        events_gauge.labels(event_type=event_type).set(count)

    # Redis queue & worker aggregates
    try:
        for spider in KNOWN_SPIDERS:
            start_depth = int(redis_client.llen(f"cp:{spider}:start_urls"))
            req_depth = int(redis_client.zcard(f"cp:{spider}:requests"))
            queue_gauge.labels(queue=f"{spider}:start_urls").set(start_depth)
            queue_gauge.labels(queue=f"{spider}:requests").set(req_depth)

        queue_gauge.labels(queue="retry:zset").set(int(redis_client.zcard(RETRY_ZSET_KEY)))
        queue_gauge.labels(queue="dlq").set(int(redis_client.llen(DLQ_LIST_KEY)))

        heartbeat_keys = list(redis_client.scan_iter(match=f"{HEARTBEAT_PREFIX}*"))
        workers_gauge.set(len(heartbeat_keys))
    except redis.RedisError:
        workers_gauge.set(0)

    return generate_latest(registry), CONTENT_TYPE_LATEST
