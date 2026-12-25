import pytest

from inventory.models import Product, ValidationError
from inventory.service import InsufficientStock, InventoryService, NotFound
from inventory.store import ProductStore


@pytest.fixture
def service():
    svc = InventoryService(ProductStore())
    svc.create(Product("BOLT-1", "Hex bolt", 25, quantity=40))
    svc.create(Product("NUT-1", "Hex nut", 10, quantity=2))
    yield svc
    svc.store.close()


def test_get_is_case_insensitive(service):
    assert service.get("bolt-1").name == "Hex bolt"


def test_get_unknown_raises(service):
    with pytest.raises(NotFound):
        service.get("NOPE")


def test_reserve_persists_new_quantity(service):
    service.reserve("BOLT-1", 15)
    assert service.get("BOLT-1").quantity == 25


def test_reserve_is_all_or_nothing(service):
    with pytest.raises(InsufficientStock) as info:
        service.reserve("NUT-1", 5)
    assert info.value.available == 2
    assert service.get("NUT-1").quantity == 2


@pytest.mark.parametrize("bad", [0, -3, "4"])
def test_reserve_rejects_bad_quantities(service, bad):
    with pytest.raises(ValidationError):
        service.reserve("BOLT-1", bad)


def test_restock_adds_units(service):
    service.restock("NUT-1", 8)
    assert service.get("NUT-1").quantity == 10


def test_page_metadata(service):
    for i in range(3):
        service.create(Product(f"WASHER-{i}", "Washer", 5, quantity=100))
    result = service.page(page=2, size=2)
    assert result["total"] == 5
    assert result["pages"] == 3
    assert [p["sku"] for p in result["items"]] == ["WASHER-0", "WASHER-1"]


def test_page_rejects_page_zero(service):
    with pytest.raises(ValidationError):
        service.page(page=0)


def test_low_stock_explicit_threshold(service):
    assert [p.sku for p in service.low_stock(threshold=3)] == ["NUT-1"]
