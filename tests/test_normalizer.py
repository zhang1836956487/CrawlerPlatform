"""Unit tests for luxury watch entity normalization."""

from decimal import Decimal

from crawler_platform.domain.normalizer import normalize_watch_item, parse_price
from crawler_platform.domain.schemas import ListingStatus, RawWatchItem


def test_normalize_cartier_from_nashville() -> None:
    raw = RawWatchItem(
        source="nashville_watch",
        external_id="100044",
        product_url="https://nashvillewatch.com/product/cartier-santos/",
        title="Cartier Santos De Cartier Large ADLC Black Dial WSSA0039 &#8211; 2026",
        raw_price=Decimal("7950.00"),
        currency="USD",
        status=ListingStatus.AVAILABLE,
        description="Unworn condition, box and papers included.",
        image_urls=["https://example.com/1.jpg", "https://example.com/1.jpg"],
    )

    norm = normalize_watch_item(raw)
    assert norm.brand == "Cartier"
    assert norm.brand_zh == "卡地亚"
    assert norm.series == "Santos de Cartier"
    assert norm.reference_no == "WSSA0039"
    assert norm.production_year == 2026
    assert norm.condition == "unworn"
    assert norm.has_box_papers is True
    assert norm.price_amount == Decimal("7950.00")
    assert norm.image_urls == ["https://example.com/1.jpg"]
    assert len(norm.payload_hash) == 64


def test_normalize_rolex_submariner_and_case_size() -> None:
    raw = RawWatchItem(
        source="wind_vintage",
        external_id="SBUXYT1234",
        product_url="https://www.windvintage.com/rolex-submariner-126610lv",
        title="Rolex Submariner Date 41mm Ref. 126610LV Green Bezel 2023 Full Set",
        raw_price="$15,950",
        currency="usd",
        status=ListingStatus.AVAILABLE,
    )

    norm = normalize_watch_item(raw)
    assert norm.brand == "Rolex"
    assert norm.brand_zh == "劳力士"
    assert norm.series == "Submariner Date"
    assert norm.reference_no == "126610LV"
    assert norm.case_size_mm == 41
    assert norm.production_year == 2023
    assert norm.has_box_papers is True
    assert norm.price_amount == Decimal("15950.00")
    assert norm.currency == "USD"


def test_parse_price_edge_cases() -> None:
    assert parse_price("$290,000") == Decimal("290000.00")
    assert parse_price("INQUIRE") is None
    assert parse_price("SOLD") is None
    assert parse_price(0) is None
    assert parse_price(None) is None
