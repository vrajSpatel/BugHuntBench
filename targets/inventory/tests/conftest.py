import pytest

from inventory import create_app

SEED = [
    ("MUG-01", "Coffee mug", 1299, 12),
    ("TEE-02", "Logo t-shirt", 2499, 3),
    ("CAP-03", "Baseball cap", 1999, 0),
    ("PEN-04", "Gel pen", 199, 150),
]


@pytest.fixture
def api():
    app = create_app()
    yield app
    app.service.store.close()


@pytest.fixture
def stocked(api):
    for sku, name, price, quantity in SEED:
        api.handle("POST", "/products", {"sku": sku, "name": name, "price_cents": price, "quantity": quantity})
    return api
