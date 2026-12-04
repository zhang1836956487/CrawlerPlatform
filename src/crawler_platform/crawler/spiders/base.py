"""Shared RedisSpider base class supporting JSON seed payloads with custom metadata."""

from __future__ import annotations

import json
from typing import Any

from scrapy import Request
from scrapy_redis.spiders import RedisSpider


class BaseWatchRedisSpider(RedisSpider):
    """RedisSpider that accepts either plain URLs or JSON seed payloads from Redis."""

    source_name: str = "unknown"

    def make_request_from_data(self, data: bytes) -> Request:
        text = data.decode("utf-8").strip()
        if text.startswith("{"):
            payload: dict[str, Any] = json.loads(text)
            url = str(payload["url"])
            meta = dict(payload.get("meta", {}))
            dont_filter = bool(payload.get("dont_filter", True))
            return Request(url=url, meta=meta, dont_filter=dont_filter)
        return Request(url=text, dont_filter=True)
