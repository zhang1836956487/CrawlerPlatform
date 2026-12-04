"""FastAPI control plane for job triggering, cluster status, listings, and change radar."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Any

import redis
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session

from crawler_platform import __version__
from crawler_platform.api.metrics import KNOWN_SPIDERS, render_prometheus_metrics
from crawler_platform.config import get_settings
from crawler_platform.crawler.extensions import HEARTBEAT_PREFIX
from crawler_platform.crawler.middlewares import DLQ_LIST_KEY, RETRY_ZSET_KEY
from crawler_platform.db.models import ListingEvent, WatchListing
from crawler_platform.db.session import get_db
from crawler_platform.logging import configure_logging

configure_logging()

app = FastAPI(
    title="CrawlerPlatform Control Plane",
    version=__version__,
    description=(
        "Distributed luxury watch data ingestion and price-monitoring API "
        "powered by Scrapy-Redis, PostgreSQL, Redis, and FastAPI."
    ),
)

DEFAULT_SEEDS: dict[str, str] = {
    "nashville_watch": "https://nashvillewatch.com/wp-json/wc/store/v1/products?per_page=50&page=1",
    "wind_vintage": "https://www.windvintage.com/watches",
}


def get_redis_client() -> redis.Redis:
    """Dependency returning a Redis client."""
    settings = get_settings()
    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


class TriggerJobRequest(BaseModel):
    """Payload to enqueue a crawl job into Scrapy-Redis."""

    spider: str = Field(description="Target spider name: nashville_watch or wind_vintage")
    seed_url: str | None = Field(default=None, description="Optional override seed URL")
    max_pages: int = Field(default=0, ge=0, le=500, description="0 means all pages")
    reset_dupefilter: bool = Field(
        default=False, description="Clear spider dupefilter before enqueuing"
    )


class ListingOut(BaseModel):
    """Normalized watch listing response schema."""

    id: int
    source: str
    external_id: str
    product_url: str
    title: str
    brand: str
    brand_zh: str | None
    series: str | None
    reference_no: str | None
    case_size_mm: int | None
    production_year: int | None
    condition: str | None
    has_box_papers: bool | None
    price_amount: Decimal | None
    currency: str
    status: str
    primary_image_url: str | None
    image_count: int
    first_seen_at: datetime
    last_seen_at: datetime


class EventOut(BaseModel):
    """Price or stock change event response schema."""

    id: int
    listing_id: int
    source: str
    event_type: str
    old_price: Decimal | None
    new_price: Decimal | None
    price_delta: Decimal | None
    old_status: str | None
    new_status: str | None
    details: dict[str, Any]
    detected_at: datetime


@app.get("/healthz")
def healthz(
    db: Session = Depends(get_db),
    r: redis.Redis = Depends(get_redis_client),
) -> dict[str, Any]:
    """Readiness & liveness check for PostgreSQL and Redis."""
    db_ok = False
    redis_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    try:
        redis_ok = bool(r.ping())
    except Exception:
        redis_ok = False

    status = "ok" if (db_ok and redis_ok) else "degraded"
    return {
        "status": status,
        "version": __version__,
        "postgres": db_ok,
        "redis": redis_ok,
    }


@app.get("/metrics")
def metrics(
    db: Session = Depends(get_db),
    r: redis.Redis = Depends(get_redis_client),
) -> Response:
    """Prometheus scrape endpoint."""
    payload, content_type = render_prometheus_metrics(db=db, redis_client=r)
    return Response(content=payload, media_type=content_type)


@app.post("/api/v1/jobs/trigger")
def trigger_job(
    body: TriggerJobRequest,
    r: redis.Redis = Depends(get_redis_client),
) -> dict[str, Any]:
    """Push a crawl seed into the Scrapy-Redis queue for distributed consumption."""
    if body.spider not in KNOWN_SPIDERS:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown spider '{body.spider}'. Allowed: {list(KNOWN_SPIDERS)}",
        )

    seed_url = body.seed_url or DEFAULT_SEEDS[body.spider]
    if body.reset_dupefilter:
        r.delete(f"{body.spider}:dupefilter")

    queue_key = f"cp:{body.spider}:start_urls"
    payload = json.dumps(
        {
            "url": seed_url,
            "meta": {"max_pages": body.max_pages},
            "dont_filter": True,
        }
    )
    r.lpush(queue_key, payload)
    return {
        "queued": True,
        "spider": body.spider,
        "queue_key": queue_key,
        "seed_url": seed_url,
        "max_pages": body.max_pages,
    }


@app.get("/api/v1/cluster/status")
def cluster_status(r: redis.Redis = Depends(get_redis_client)) -> dict[str, Any]:
    """Report active worker heartbeats, queue depths, delayed retries, and DLQ length."""
    workers: list[dict[str, Any]] = []
    for key in r.scan_iter(match=f"{HEARTBEAT_PREFIX}*"):
        raw = r.get(key)
        if raw:
            try:
                workers.append(json.loads(raw))
            except json.JSONDecodeError:
                continue

    queues: dict[str, dict[str, int]] = {}
    for spider in KNOWN_SPIDERS:
        queues[spider] = {
            "start_urls": int(r.llen(f"cp:{spider}:start_urls")),
            "requests": int(r.zcard(f"cp:{spider}:requests")),
        }

    return {
        "active_workers": workers,
        "queues": queues,
        "delayed_retry_count": int(r.zcard(RETRY_ZSET_KEY)),
        "dlq_count": int(r.llen(DLQ_LIST_KEY)),
    }


@app.post("/api/v1/dlq/replay")
def replay_dlq(
    limit: int = Query(default=10, ge=1, le=100),
    r: redis.Redis = Depends(get_redis_client),
) -> dict[str, Any]:
    """Replay up to `limit` dead-lettered requests back into their spider start queues."""
    replayed = 0
    for _ in range(limit):
        raw = r.rpop(DLQ_LIST_KEY)
        if not raw:
            break
        try:
            item = json.loads(raw)
            spider = str(item["spider"])
            url = str(item["url"])
            r.lpush(
                f"cp:{spider}:start_urls",
                json.dumps({"url": url, "meta": {"cp_retry_count": 0}, "dont_filter": True}),
            )
            replayed += 1
        except (KeyError, json.JSONDecodeError):
            continue
    return {"replayed": replayed, "remaining_dlq": int(r.llen(DLQ_LIST_KEY))}


@app.get("/api/v1/listings", response_model=list[ListingOut])
def list_watches(
    source: str | None = None,
    brand: str | None = None,
    reference_no: str | None = None,
    status: str | None = None,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ListingOut]:
    """Query normalized luxury watch listings with filters."""
    stmt = select(WatchListing)
    if source:
        stmt = stmt.where(WatchListing.source == source)
    if brand:
        stmt = stmt.where(WatchListing.brand.ilike(f"%{brand}%"))
    if reference_no:
        stmt = stmt.where(WatchListing.reference_no.ilike(f"%{reference_no}%"))
    if status:
        stmt = stmt.where(WatchListing.status == status)
    if min_price is not None:
        stmt = stmt.where(WatchListing.price_amount >= min_price)
    if max_price is not None:
        stmt = stmt.where(WatchListing.price_amount <= max_price)

    stmt = stmt.order_by(desc(WatchListing.last_seen_at)).offset(offset).limit(limit)
    rows = db.execute(stmt).scalars().all()

    return [
        ListingOut(
            id=row.id,
            source=row.source,
            external_id=row.external_id,
            product_url=row.product_url,
            title=row.title,
            brand=row.brand,
            brand_zh=row.brand_zh,
            series=row.series,
            reference_no=row.reference_no,
            case_size_mm=row.case_size_mm,
            production_year=row.production_year,
            condition=row.condition,
            has_box_papers=row.has_box_papers,
            price_amount=row.price_amount,
            currency=row.currency,
            status=row.status,
            primary_image_url=row.primary_image_url,
            image_count=len(row.image_urls or []),
            first_seen_at=row.first_seen_at,
            last_seen_at=row.last_seen_at,
        )
        for row in rows
    ]


@app.get("/api/v1/events", response_model=list[EventOut])
def list_events(
    event_type: str | None = None,
    source: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[EventOut]:
    """Query recent price drops, price increases, new listings, and sold-out events."""
    stmt = select(ListingEvent)
    if event_type:
        stmt = stmt.where(ListingEvent.event_type == event_type)
    if source:
        stmt = stmt.where(ListingEvent.source == source)
    stmt = stmt.order_by(desc(ListingEvent.detected_at)).limit(limit)
    rows = db.execute(stmt).scalars().all()

    return [
        EventOut(
            id=row.id,
            listing_id=row.listing_id,
            source=row.source,
            event_type=row.event_type,
            old_price=row.old_price,
            new_price=row.new_price,
            price_delta=row.price_delta,
            old_status=row.old_status,
            new_status=row.new_status,
            details=row.details,
            detected_at=row.detected_at,
        )
        for row in rows
    ]
