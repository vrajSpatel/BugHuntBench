# inventory

A small stock-keeping service: products in SQLite, reservations and restocks,
and an HTTP-style API that doesn't need a running server.

```python
from inventory import create_app

api = create_app()
api.handle("POST", "/products", {"sku": "MUG-01", "name": "Coffee mug", "price_cents": 1299, "quantity": 12})
api.handle("POST", "/products/MUG-01/reserve", {"quantity": 2})
api.handle("GET", "/products/low-stock")
```

Routes:

| Method | Path | Notes |
|---|---|---|
| GET | `/products?page=&size=&sort=` | pages start at 1 |
| POST | `/products` | 201 on success, 409 if the SKU exists |
| GET | `/products/search?q=` | at least 2 characters |
| GET | `/products/low-stock?threshold=` | default reorder point is 5 units |
| GET | `/products/{sku}` | 404 if unknown |
| POST | `/products/{sku}/reserve` | 409 when there isn't enough stock |
| POST | `/products/{sku}/restock` | |

Run the tests with `python -m pytest`. Only the standard library is used.
