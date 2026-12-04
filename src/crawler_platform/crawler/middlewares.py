"""Custom Scrapy downloader middlewares for exponential backoff, ZSet retry, and DLQ."""

from __future__ import annotations

import json
import time
from typing import Any

import redis
from scrapy import Request, Spider
from scrapy.crawler import Crawler
from scrapy.exceptions import IgnoreRequest
from scrapy.http import Response

from crawler_platform.config import get_settings
from crawler_platform.logging import get_logger

logger = get_logger(__name__)

RETRY_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504, 522, 524})
BACKOFF_BASE_SECONDS = 30
RETRY_ZSET_KEY = "cp:retry:zset"
DLQ_LIST_KEY = "cp:dlq"


class DelayedRetryAndDLQMiddleware:
    """Routes transient HTTP/network failures into a Redis ZSet with exponential backoff.

    Once a request exhausts `max_retries`, it is pushed into `cp:dlq` (Dead Letter Queue)
    for operator inspection and replay via the FastAPI control plane.
    """

    def __init__(self, redis_url: str, max_retries: int) -> None:
        self.redis_client: redis.Redis = redis.Redis.from_url(redis_url, decode_responses=True)
        self.max_retries = max_retries

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> DelayedRetryAndDLQMiddleware:
        settings = get_settings()
        max_retries = int(
            crawler.settings.getint("MAX_DELAYED_RETRIES", settings.crawler_max_retries)
        )
        redis_url = str(crawler.settings.get("REDIS_URL", settings.redis_url))
        return cls(redis_url=redis_url, max_retries=max_retries)

    def process_response(
        self, request: Request, response: Response, spider: Spider
    ) -> Response | Request:
        if response.status in RETRY_STATUS_CODES:
            self._schedule_retry_or_dlq(
                request=request,
                spider=spider,
                reason=f"http_{response.status}",
            )
            raise IgnoreRequest(f"Routed to delayed retry/DLQ due to HTTP {response.status}")
        return response

    def process_exception(self, request: Request, exception: Exception, spider: Spider) -> None:
        self._schedule_retry_or_dlq(
            request=request,
            spider=spider,
            reason=f"exception_{type(exception).__name__}",
        )
        raise IgnoreRequest(f"Routed to delayed retry/DLQ due to {type(exception).__name__}")

    def _schedule_retry_or_dlq(self, request: Request, spider: Spider, reason: str) -> None:
        retry_count = int(request.meta.get("cp_retry_count", 0))
        payload: dict[str, Any] = {
            "spider": spider.name,
            "url": request.url,
            "retry_count": retry_count + 1,
            "reason": reason,
            "failed_at": int(time.time()),
        }

        if retry_count < self.max_retries:
            delay_seconds = BACKOFF_BASE_SECONDS * (2**retry_count)
            next_run_ts = time.time() + delay_seconds
            try:
                self.redis_client.zadd(RETRY_ZSET_KEY, {json.dumps(payload): next_run_ts})
            except redis.RedisError as err:
                logger.warning("redis_retry_zadd_failed", error=str(err), url=request.url)
            logger.warning(
                "request_scheduled_delayed_retry",
                spider=spider.name,
                url=request.url,
                reason=reason,
                attempt=retry_count + 1,
                delay_seconds=delay_seconds,
            )
        else:
            try:
                self.redis_client.lpush(DLQ_LIST_KEY, json.dumps(payload))
            except redis.RedisError as err:
                logger.error("redis_dlq_push_failed", error=str(err), url=request.url)
            logger.error(
                "request_sent_to_dlq",
                spider=spider.name,
                url=request.url,
                reason=reason,
                attempts=retry_count,
            )
