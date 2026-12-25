import pytest

from inventory.models import Product
from inventory.store import ProductStore


@pytest.fixture
def store():
    s = ProductStore()
    s.add(Product("BOLT-1", "Hex bolt", 25, quantity=40, tags=["metal"]))
    s.add(Product("NUT-1", "Hex nut", 10, quantity=2))
    s.add(Product("GLUE-1", "Wood glue", 899, quantity=7, tags=["adhesive", "wood"]))
    yield s
    s.close()


def test_round_trip_keeps_tags(store):
    assert store.get("GLUE-1").tags == ["adhesive", "wood"]


def test_get_missing_returns_none(store):
    assert store.get("NOPE") is None


def test_set_quantity(store):
    store.set_quantity("NUT-1", 9)
    assert store.get("NUT-1").quantity == 9


def test_search_matches_substring_case_insensitively(store):
    assert [p.sku for p in store.search("HEX")] == ["BOLT-1", "NUT-1"]


def test_page_and_count(store):
    assert store.count() == 3
    assert [p.sku for p in store.page(offset=1, limit=1)] == ["GLUE-1"]


def test_page_rejects_unknown_columns(store):
    with pytest.raises(ValueError):
        store.page(offset=0, limit=10, sort="name; DROP TABLE products")
