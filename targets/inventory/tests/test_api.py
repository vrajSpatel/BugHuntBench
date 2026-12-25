def test_create_and_fetch_product(api):
    resp = api.handle(
        "POST", "/products", {"sku": "mug-01", "name": " Coffee mug ", "price_cents": 1299, "quantity": 4}
    )
    assert resp.status == 201
    assert resp.body["sku"] == "MUG-01"

    fetched = api.handle("GET", "/products/MUG-01")
    assert fetched.status == 200
    assert fetched.body["name"] == "Coffee mug"
    assert fetched.body["quantity"] == 4


def test_duplicate_sku_is_a_conflict(stocked):
    resp = stocked.handle("POST", "/products", {"sku": "MUG-01", "name": "Another mug", "price_cents": 100})
    assert resp.status == 409


def test_missing_fields_are_rejected(api):
    resp = api.handle("POST", "/products", {"sku": "X-1"})
    assert resp.status == 400
    assert "name" in resp.body["error"]


def test_body_is_required(api):
    assert api.handle("POST", "/products").status == 400


def test_negative_price_is_rejected(api):
    resp = api.handle("POST", "/products", {"sku": "X-1", "name": "x", "price_cents": -5})
    assert resp.status == 400


def test_unknown_product_is_404(stocked):
    assert stocked.handle("GET", "/products/NOPE-99").status == 404


def test_unknown_route_and_wrong_method(api):
    assert api.handle("GET", "/nothing-here").status == 404
    resp = api.handle("DELETE", "/products")
    assert resp.status == 405
    assert resp.body["allowed"] == ["GET", "POST"]


def test_reserve_reduces_stock(stocked):
    resp = stocked.handle("POST", "/products/MUG-01/reserve", {"quantity": 5})
    assert resp.status == 200
    assert resp.body["quantity"] == 7


def test_reserve_more_than_available(stocked):
    resp = stocked.handle("POST", "/products/TEE-02/reserve", {"quantity": 10})
    assert resp.body["available"] == 3


def test_reserve_requires_quantity(stocked):
    assert stocked.handle("POST", "/products/MUG-01/reserve", {}).status == 400


def test_restock(stocked):
    resp = stocked.handle("POST", "/products/CAP-03/restock", {"quantity": 20})
    assert resp.status == 200
    assert resp.body["quantity"] == 20


def test_list_products_first_page(stocked):
    resp = stocked.handle("GET", "/products?page=1&size=2")
    assert resp.status == 200
    assert [p["sku"] for p in resp.body["items"]] == ["CAP-03", "MUG-01"]
    assert resp.body["total"] == 4


def test_list_products_sorted_by_price(stocked):
    resp = stocked.handle("GET", "/products?sort=price_cents&size=10")
    assert [p["sku"] for p in resp.body["items"]] == ["PEN-04", "MUG-01", "CAP-03", "TEE-02"]


def test_bad_sort_column_is_rejected(stocked):
    assert stocked.handle("GET", "/products?sort=password").status == 400


def test_bad_page_param(stocked):
    assert stocked.handle("GET", "/products?page=two").status == 400


def test_search(stocked):
    resp = stocked.handle("GET", "/products/search?q=mug")
    assert resp.status == 200
    assert [p["sku"] for p in resp.body] == ["MUG-01"]


def test_search_needs_two_characters(stocked):
    assert stocked.handle("GET", "/products/search?q=m").status == 400


def test_low_stock_with_threshold(stocked):
    resp = stocked.handle("GET", "/products/low-stock?threshold=4")
    assert sorted(p["sku"] for p in resp.body) == ["CAP-03", "TEE-02"]


def test_request_id_header(api):
    resp = api.handle("GET", "/products")
    assert resp.headers["x-request-id"].startswith("req-")


def test_request_id_is_echoed(api):
    resp = api.handle("GET", "/products", headers={"x-request-id": "abc"})
    assert resp.headers["x-request-id"] == "abc"
