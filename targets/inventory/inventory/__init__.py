"""Tiny inventory service: products, stock reservations and an HTTP-style API."""

from .api import InventoryAPI, Response
from .service import InventoryService
from .store import ProductStore

__all__ = ["InventoryAPI", "InventoryService", "ProductStore", "Response", "create_app"]


def create_app(db_path: str = ":memory:") -> InventoryAPI:
    """Wire the store, service and API together."""
    return InventoryAPI(InventoryService(ProductStore(db_path)))
