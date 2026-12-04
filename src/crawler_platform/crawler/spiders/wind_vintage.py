"""Wind Vintage spider demonstrating HTML/XPath listing & detail parsing."""

from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import urlparse

from scrapy import Request, Selector
from scrapy.http import Response

from crawler_platform.crawler.spiders.base import BaseWatchRedisSpider
from crawler_platform.domain.schemas import ListingStatus, RawWatchItem

_PRICE_LINE_RE = re.compile(
    r"PRICE\s*:\s*(\$[0-9,]+(?:\.\d{2})?|SOLD|ON HOLD|INQUIRE)", re.IGNORECASE
)
_ITEM_CODE_RE = re.compile(r"\(Item\s+([A-Z0-9\-]+)\)", re.IGNORECASE)


def parse_wind_vintage_listing_cards(html_text: str) -> list[dict[str, str]]:
    """Pure HTML parser extracting watch detail links and card titles from /watches."""
    sel = Selector(text=html_text)
    cards: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for slide in sel.css('div.slide[data-type="image"]'):
        href = (slide.css("a.image-slide-anchor::attr(href)").get() or "").strip()
        title = (slide.css("div.image-slide-title::text").get() or "").strip()
        thumb = (
            slide.css("img.thumb-image::attr(data-src)").get()
            or slide.css("img.thumb-image::attr(data-image)").get()
            or ""
        ).strip()

        if not href or not title:
            continue
        # Skip non-watch promotional cards (books, clocks, external links)
        parsed = urlparse(href)
        if parsed.netloc and "windvintage.com" not in parsed.netloc:
            continue
        if any(skip in title.lower() for skip in ("order our book", "persée empire clock")):
            continue
        if href in seen_urls:
            continue
        seen_urls.add(href)
        cards.append({"url": href, "title": title, "thumbnail": thumb})

    return cards


def parse_wind_vintage_detail(
    *,
    html_text: str,
    url: str,
    fallback_title: str = "",
    fallback_image: str = "",
) -> RawWatchItem:
    """Pure HTML parser mapping a Wind Vintage watch detail page to RawWatchItem."""
    sel = Selector(text=html_text)
    body_text = " ".join(
        sel.xpath("//body//text()[not(ancestor::script or ancestor::style)]").getall()
    )
    body_text = re.sub(r"\s+", " ", body_text).strip()

    title = (
        fallback_title
        or (sel.css("meta[property='og:title']::attr(content)").get() or "").split("—")[0].strip()
        or (sel.css("title::text").get() or "").split("—")[0].strip()
    )

    price_match = _PRICE_LINE_RE.search(body_text)
    raw_price: str | None = price_match.group(1) if price_match else None

    status = ListingStatus.AVAILABLE
    if raw_price and raw_price.upper() in ("SOLD", "ON HOLD"):
        status = ListingStatus.SOLD
        raw_price = None
    elif re.search(r"\bSOLD\b", body_text[:1500]):
        status = ListingStatus.SOLD

    item_match = _ITEM_CODE_RE.search(body_text)
    slug = urlparse(url).path.strip("/").split("/")[-1]
    external_id = item_match.group(1).upper() if item_match else slug

    gallery_imgs = [
        img.strip()
        for img in sel.css("img::attr(data-image), img::attr(data-src)").getall()
        if img and "images.squarespace-cdn.com" in img
    ]
    if fallback_image and fallback_image not in gallery_imgs:
        gallery_imgs.insert(0, fallback_image)

    description = (sel.css("meta[property='og:description']::attr(content)").get() or "").strip()

    return RawWatchItem(
        source="wind_vintage",
        external_id=external_id,
        product_url=url,
        title=title,
        raw_price=raw_price,
        currency="USD",
        status=status,
        description=description or body_text[:500],
        primary_image_url=gallery_imgs[0] if gallery_imgs else None,
        image_urls=gallery_imgs,
        raw_payload={
            "url": url,
            "title": title,
            "external_id": external_id,
            "raw_price": raw_price,
            "status": status.value,
            "image_count": len(gallery_imgs),
        },
    )


class WindVintageSpider(BaseWatchRedisSpider):
    """Distributed HTML/XPath spider for windvintage.com/watches."""

    name = "wind_vintage"
    source_name = "wind_vintage"
    allowed_domains = ["windvintage.com", "www.windvintage.com"]
    redis_key = "cp:wind_vintage:start_urls"

    DEFAULT_SEED_URL = "https://www.windvintage.com/watches"

    def parse(self, response: Response) -> Iterator[Request]:
        cards = parse_wind_vintage_listing_cards(response.text)
        max_items = int(response.meta.get("max_pages", 0))
        if max_items > 0:
            cards = cards[:max_items]

        for card in cards:
            yield Request(
                url=response.urljoin(card["url"]),
                callback=self.parse_detail,
                meta={
                    "fallback_title": card["title"],
                    "fallback_image": card["thumbnail"],
                },
                dont_filter=False,
            )

    def parse_detail(self, response: Response) -> Iterator[RawWatchItem]:
        yield parse_wind_vintage_detail(
            html_text=response.text,
            url=response.url,
            fallback_title=str(response.meta.get("fallback_title", "")),
            fallback_image=str(response.meta.get("fallback_image", "")),
        )
