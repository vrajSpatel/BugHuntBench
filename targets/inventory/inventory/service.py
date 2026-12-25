"""Business rules: reservations, restocks, paging and low-stock queries."""

from __future__ import annotations

import math

from .models import Product, ValidationError, normalize_sku
from .store import SORTABLE_COLUMNS, ProductStore

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


class NotFound(LookupError):
    """No product with that SKU (404)."""


class AlreadyExists(Exception):
    """The SKU is taken (409)."""


class InsufficientStock(Exception):
    def __init__(self, sku: str, requested: int, available: int):
        super().__init__(f"{sku}: requested {requested}, only {available} left")
        self.requested = requested
        self.available = available


class InventoryService:
    def __init__(self, store: ProductStore):
        self.store = store

    def get(self, sku: str) -> Product:
        product = self.store.get(normalize_sku(sku))
        if product is None:
            raise NotFound(sku)
        return product

    def create(self, product: Product) -> Product:
        if self.store.get(product.sku) is not None:
            raise AlreadyExists(f"{product.sku} already exists")
        self.store.add(product)
        return product

    def reserve(self, sku: str, quantity: int) -> Product:
        """Take `quantity` units out of stock. All or nothing."""
        _check_positive(quantity)
        product = self.get(sku)
        if product.quantity < quantity:
            raise InsufficientStock(product.sku, quantity, product.quantity)
        product.quantity -= quantity
        self.store.set_quantity(product.sku, product.quantity)
        return product

    def restock(self, sku: str, quantity: int) -> Product:
        _check_positive(quantity)
        product = self.get(sku)
        product.quantity += quantity
        self.store.set_quantity(product.sku, product.quantity)
        return product

    def page(self, page: int = 1, size: int = DEFAULT_PAGE_SIZE, sort: str = "sku") -> dict:
        if page < 1:
            raise ValidationError("page numbers start at 1")
        if sort not in SORTABLE_COLUMNS:
            raise ValidationError("sort must be one of " + ", ".join(SORTABLE_COLUMNS))
        size = max(1, min(size, MAX_PAGE_SIZE))
        total = self.store.count()
        items = self.store.page(offset=(page - 1) * size, limit=size, sort=sort)
        return {
            "items": [p.to_dict() for p in items],
            "page": page,
            "pages": math.ceil(total / size),
            "total": total,
        }

    def search(self, text: str) -> list[Product]:
        text = text.strip()
        if len(text) < 2:
            raise ValidationError("search text needs at least 2 characters")
        return self.store.search(text)

    def low_stock(self, threshold: int = 5) -> list[Product]:
        """Products below the reorder point (5 units unless the caller says otherwise)."""
        return [p for p in self.store.all() if p.quantity < threshold]


def _check_positive(quantity: int) -> None:
    if not isinstance(quantity, int) or quantity <= 0:
        raise ValidationError("quantity must be a positive integer")
