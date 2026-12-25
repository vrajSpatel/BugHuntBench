"""SQLite persistence for products.

One connection per store. Writes take a lock so the store can be shared by
request threads.
"""

from __future__ import annotations

import json
import sqlite3
import threading

from .models import Product

SORTABLE_COLUMNS = ("sku", "name", "price_cents", "quantity")


def _to_product(row: sqlite3.Row) -> Product:
    return Product(
        sku=row["sku"],
        name=row["name"],
        price_cents=row["price_cents"],
        quantity=row["quantity"],
        tags=json.loads(row["tags"]),
    )


class ProductStore:
    def __init__(self, path: str = ":memory:"):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS products (
                sku TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                price_cents INTEGER NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 0,
                tags TEXT NOT NULL DEFAULT '[]'
            )
            """
        )

    def close(self) -> None:
        self._conn.close()

    def add(self, product: Product) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO products (sku, name, price_cents, quantity, tags) VALUES (?, ?, ?, ?, ?)",
                (product.sku, product.name, product.price_cents, product.quantity, json.dumps(product.tags)),
            )

    def get(self, sku: str) -> Product | None:
        row = self._conn.execute("SELECT * FROM products WHERE sku = ?", (sku,)).fetchone()
        return _to_product(row) if row else None

    def set_quantity(self, sku: str, quantity: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE products SET quantity = ? WHERE sku = ?", (quantity, sku))

    def search(self, text: str) -> list[Product]:
        rows = self._conn.execute(
            "SELECT * FROM products WHERE name LIKE ? ORDER BY name",
            (f"%{text}%",),
        ).fetchall()
        return [_to_product(row) for row in rows]

    def page(self, offset: int, limit: int, sort: str = "sku") -> list[Product]:
        if sort not in SORTABLE_COLUMNS:
            raise ValueError(f"cannot sort by {sort!r}")
        # Column names can't be bound as parameters, hence the whitelist above.
        rows = self._conn.execute(
            f"SELECT * FROM products ORDER BY {sort} LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [_to_product(row) for row in rows]

    def all(self) -> list[Product]:
        rows = self._conn.execute("SELECT * FROM products ORDER BY sku").fetchall()
        return [_to_product(row) for row in rows]

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
