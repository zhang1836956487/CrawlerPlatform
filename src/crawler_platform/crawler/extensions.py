"""Scrapy extension for Redis worker heartbeats, ZSet retry promotion, and CrawlRun telemetry."""

from __future__ import annotations

import contextlib
import json
import time
import uuid

import redis
from scrapy import Spider, signals
from scrapy.crawler import Crawler
from twisted.internet import task

from crawler_platform.config import get_settings
from crawler_platform.crawler.middlewares import RETRY_ZSET_KEY
from crawler_platform.db.models import CrawlRun, utc_now
from crawler_platform.db.session import get_session_factory
from crawler_platform.logging import configure_logging, get_logger

logger = get_logger(__name__)

HEARTBEAT_PREFIX = "cp:heartbeat:"
HEARTBEAT_TTL_SECONDS = 35
HEARTBEAT_INTERVAL_SECONDS = 15.0


class WorkerTelemetryExtension:
    """Publishes worker liveness heartbeats to Redis and promotes due delayed retries."""

    def __init__(self, crawler: Crawler) -> None:
        configure_logging()
        self.crawler = crawler
        self.settings = get_settings()
        self.redis_client: redis.Redis = redis.Redis.from_url(
            self.settings.redis_url, decode_responses=True
        )
        self.worker_id = self.settings.worker_id
        self.run_id = f"{self.worker_id}-{uuid.uuid4().hex[:8]}"
        self._loop: task.LoopingCall | None = None
        self._spider_name = "unknown"

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> WorkerTelemetryExtension:
        ext = cls(crawler)
        crawler.signals.connect(ext.spider_opened, signal=signals.spider_opened)
        crawler.signals.connect(ext.spider_closed, signal=signals.spider_closed)
        return ext

    def spider_opened(self, spider: Spider) -> None:
        self._spider_name = spider.name
        self._record_run_start()
        self._publish_heartbeat()
        self._loop = task.LoopingCall(self._tick)
        self._loop.start(HEARTBEAT_INTERVAL_SECONDS, now=False)
        logger.info(
            "worker_started", worker_id=self.worker_id, spider=spider.name, run_id=self.run_id
        )

    def spider_closed(self, spider: Spider, reason: str) -> None:
        if self._loop and self._loop.running:
            self._loop.stop()
        self._record_run_finish(reason)
        with contextlib.suppress(redis.RedisError):
            self.redis_client.delete(f"{HEARTBEAT_PREFIX}{self.worker_id}")
        logger.info("worker_stopped", worker_id=self.worker_id, spider=spider.name, reason=reason)

    def _tick(self) -> None:
        self._publish_heartbeat()
        self._promote_due_retries()

    def _publish_heartbeat(self) -> None:
        stats = self.crawler.stats.get_stats() if self.crawler.stats else {}
        payload = {
            "worker_id": self.worker_id,
            "spider": self._spider_name,
            "run_id": self.run_id,
            "ts": int(time.time()),
            "items_scraped": int(stats.get("item_scraped_count", 0)),
            "items_dropped": int(stats.get("item_dropped_count", 0)),
            "events_emitted": int(stats.get("cp/events_emitted", 0)),
        }
        try:
            self.redis_client.setex(
                f"{HEARTBEAT_PREFIX}{self.worker_id}",
                HEARTBEAT_TTL_SECONDS,
                json.dumps(payload),
            )
        except redis.RedisError as err:
            logger.warning("heartbeat_publish_failed", error=str(err))

    def _promote_due_retries(self) -> None:
        """Move due items from ZSet retry queue back to the spider's start_urls queue."""
        now = time.time()
        try:
            due_items = self.redis_client.zrangebyscore(RETRY_ZSET_KEY, 0, now, start=0, num=20)
            for raw in due_items:
                data = json.loads(raw)
                if data.get("spider") != self._spider_name:
                    continue
                if self.redis_client.zrem(RETRY_ZSET_KEY, raw):
                    start_key = f"cp:{self._spider_name}:start_urls"
                    self.redis_client.lpush(
                        start_key,
                        json.dumps(
                            {"url": data["url"], "meta": {"cp_retry_count": data["retry_count"]}}
                        ),
                    )
                    logger.info("delayed_retry_promoted", spider=self._spider_name, url=data["url"])
        except (redis.RedisError, json.JSONDecodeError) as err:
            logger.warning("retry_promotion_failed", error=str(err))

    def _record_run_start(self) -> None:
        factory = get_session_factory()
        session = factory()
        try:
            session.add(
                CrawlRun(
                    run_id=self.run_id,
                    spider_name=self._spider_name,
                    worker_id=self.worker_id,
                    status="running",
                )
            )
            session.commit()
        except Exception as err:
            session.rollback()
            logger.warning("crawl_run_start_db_error", error=str(err))
        finally:
            session.close()

    def _record_run_finish(self, reason: str) -> None:
        stats = self.crawler.stats.get_stats() if self.crawler.stats else {}
        factory = get_session_factory()
        session = factory()
        try:
            run = session.query(CrawlRun).filter(CrawlRun.run_id == self.run_id).one_or_none()
            if run:
                run.status = "finished" if reason == "finished" else f"stopped:{reason}"
                run.items_scraped = int(stats.get("item_scraped_count", 0))
                run.items_dropped = int(stats.get("item_dropped_count", 0))
                run.events_emitted = int(stats.get("cp/events_emitted", 0))
                run.error_count = int(stats.get("log_count/ERROR", 0))
                run.finished_at = utc_now()
                session.commit()
        except Exception as err:
            session.rollback()
            logger.warning("crawl_run_finish_db_error", error=str(err))
        finally:
            session.close()
