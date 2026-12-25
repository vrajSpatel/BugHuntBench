import pytest

from inventory.models import ValidationError, parse_product


def test_parse_product_normalizes_fields():
    product = parse_product(
        {"sku": " ab-1 ", "name": " Widget ", "price_cents": 500, "tags": ["Red", "red ", "big"]}
    )
    assert product.sku == "AB-1"
    assert product.name == "Widget"
    assert product.tags == ["big", "red"]
    assert product.quantity == 0


def test_free_items_are_allowed():
    assert parse_product({"sku": "FREE", "name": "Sticker", "price_cents": 0}).price_cents == 0


@pytest.mark.parametrize(
    "body, field",
    [
        ({"sku": "A", "name": "x", "price_cents": 1.5}, "price_cents"),
        ({"sku": "A", "name": "x", "price_cents": 1, "quantity": -1}, "quantity"),
        ({"sku": "  ", "name": "x", "price_cents": 1}, "sku"),
        ({"sku": "A", "name": "x", "price_cents": 1, "tags": [1]}, "tags"),
    ],
)
def test_parse_product_rejects_bad_fields(body, field):
    with pytest.raises(ValidationError, match=field):
        parse_product(body)


def test_parse_product_requires_a_body():
    with pytest.raises(ValidationError):
        parse_product(None)
