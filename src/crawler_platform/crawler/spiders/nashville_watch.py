"""Nashville Watch spider consuming the public WooCommerce Store REST API."""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from scrapy import Request
from scrapy.http import Response

from crawler_platform.crawler.spiders.base import BaseWatchRedisSpider
from crawler_platform.domain.schemas import ListingStatus, RawWatchItem


def parse_nashville_product(product: dict[str, Any]) -> RawWatchItem:
    """Pure parser mapping a WooCommerce Store API product object to RawWatchItem."""
    prices = product.get("prices") or {}
    raw_minor = prices.get("price")
    minor_unit = int(prices.get("currency_minor_unit", 2))
    currency = str(prices.get("currency_code") or "USD")

    price_decimal: Decimal | None = None
    if raw_minor not in (None, ""):
        try:
            price_decimal = (Decimal(str(raw_minor)) / (Decimal(10) ** minor_unit)).quantize(
                Decimal("0.01")
            )
        except Exception:
            price_decimal = None

    images = product.get("images") or []
    image_urls = [str(img["src"]) for img in images if isinstance(img, dict) and img.get("src")]

    brands = product.get("brands") or []
    raw_brand = None
    if isinstance(brands, list) and brands:
        first_brand = brands[0]
        if isinstance(first_brand, dict):
            raw_brand = first_brand.get("name")

    in_stock = bool(product.get("is_in_stock", True))
    status = ListingStatus.AVAILABLE if in_stock else ListingStatus.SOLD

    return RawWatchItem(
        source="nashville_watch",
        external_id=str(product["id"]),
        product_url=str(product["permalink"]),
        title=str(product["name"]),
        raw_brand=raw_brand,
        raw_price=price_decimal,
        currency=currency,
        status=status,
        description=str(product.get("short_description") or product.get("description") or ""),
        primary_image_url=image_urls[0] if image_urls else None,
        image_urls=image_urls,
        raw_payload=product,
    )


class NashvilleWatchSpider(BaseWatchRedisSpider):
    """Distributed spider for nashvillewatch.com via WooCommerce Store JSON API."""

    name = "nashville_watch"
    source_name = "nashville_watch"
    allowed_domains = ["nashvillewatch.com"]
    redis_key = "cp:nashville_watch:start_urls"

    DEFAULT_SEED_URL = "https://nashvillewatch.com/wp-json/wc/store/v1/products?per_page=50&page=1"

    def parse(self, response: Response) -> Iterator[RawWatchItem | Request]:
        products = json.loads(response.text)
        if not isinstance(products, list) or not products:
            return

        for product in products:
            if isinstance(product, dict) and product.get("id") and product.get("permalink"):
                yield parse_nashville_product(product)

        # Paginate using X-WP-TotalPages header when available
        total_pages_hdr = response.headers.get(b"X-WP-TotalPages") or response.headers.get(
            b"x-wp-totalpages"
        )
        parsed = urlparse(response.url)
        query = parse_qs(parsed.query)
        current_page = int(query.get("page", ["1"])[0])
        max_pages = int(response.meta.get("max_pages", 0))

        total_pages = int(total_pages_hdr.decode("utf-8")) if total_pages_hdr else current_page
        effective_last_page = min(total_pages, max_pages) if max_pages > 0 else total_pages

        if current_page < effective_last_page:
            query["page"] = [str(current_page + 1)]
            next_url = urlunparse(parsed._replace(query=urlencode(query, doseq=True)))
            yield Request(
                url=next_url,
                callback=self.parse,
                meta={"max_pages": max_pages},
                dont_filter=True,
            )
