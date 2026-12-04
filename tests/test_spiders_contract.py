"""Offline contract tests for Nashville Watch JSON and Wind Vintage HTML parsers."""

from decimal import Decimal

from crawler_platform.crawler.spiders.nashville_watch import parse_nashville_product
from crawler_platform.crawler.spiders.wind_vintage import (
    parse_wind_vintage_detail,
    parse_wind_vintage_listing_cards,
)
from crawler_platform.domain.schemas import ListingStatus


def test_nashville_store_api_contract() -> None:
    fixture = {
        "id": 100044,
        "name": "Cartier Santos De Cartier Large ADLC Black Dial WSSA0039 &#8211; 2026",
        "permalink": "https://nashvillewatch.com/product/cartier-santos-wssa0039-2026/",
        "prices": {
            "price": "795000",
            "currency_code": "USD",
            "currency_minor_unit": 2,
        },
        "is_in_stock": True,
        "brands": [{"name": "Cartier"}],
        "short_description": "Full set unworn.",
        "images": [
            {"src": "https://nashvillewatch.com/wp-content/uploads/2026/12/img1.jpg"},
            {"src": "https://nashvillewatch.com/wp-content/uploads/2026/12/img2.jpg"},
        ],
    }

    item = parse_nashville_product(fixture)
    assert item.source == "nashville_watch"
    assert item.external_id == "100044"
    assert item.raw_price == Decimal("7950.00")
    assert item.status == ListingStatus.AVAILABLE
    assert item.raw_brand == "Cartier"
    assert len(item.image_urls) == 2


def test_wind_vintage_listing_and_detail_contract() -> None:
    listing_html = """
    <html><body>
      <div class="slide" data-type="image">
        <div class="margin-wrapper">
          <a
            href="https://www.windvintage.com/audemars-piguet-complete-calendar"
            class="image-slide-anchor"
          >
            <img
              class="thumb-image"
              data-src="https://images.squarespace-cdn.com/content/v1/abc/thumb.jpg"
            />
          </a>
          <div class="image-slide-title">Audemars Piguet Complete Calendar in 18K Yellow Gold</div>
        </div>
      </div>
      <div class="slide" data-type="image">
        <div class="margin-wrapper">
          <a href="https://www.windvintage.com/book" class="image-slide-anchor"></a>
          <div class="image-slide-title">Order Our Book! Vintage Watches</div>
        </div>
      </div>
    </body></html>
    """
    cards = parse_wind_vintage_listing_cards(listing_html)
    assert len(cards) == 1
    assert cards[0]["title"] == "Audemars Piguet Complete Calendar in 18K Yellow Gold"

    detail_html = """
    <html>
      <head>
        <meta property="og:title" content="Audemars Piguet Complete Calendar — Wind Vintage" />
        <meta property="og:description" content="Unpolished 18K yellow gold case, 36mm." />
      </head>
      <body>
        <p>PRICE: $290,000 (Item SBUXYT5854)</p>
        <img data-image="https://images.squarespace-cdn.com/content/v1/abc/1.jpg" />
        <img data-image="https://images.squarespace-cdn.com/content/v1/abc/2.jpg" />
      </body>
    </html>
    """
    item = parse_wind_vintage_detail(
        html_text=detail_html,
        url="https://www.windvintage.com/audemars-piguet-complete-calendar",
        fallback_title=cards[0]["title"],
    )
    assert item.source == "wind_vintage"
    assert item.external_id == "SBUXYT5854"
    assert item.raw_price == "$290,000"
    assert item.status == ListingStatus.AVAILABLE
    assert len(item.image_urls) == 2
