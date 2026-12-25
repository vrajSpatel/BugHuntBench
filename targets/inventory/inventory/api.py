"""A small framework-free HTTP layer.

Handlers get the parsed query string and JSON body and return a Response.
No web framework means the whole API can be tested without starting a server.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from .counter import Counter
from .models import ValidationError, parse_product
from .service import DEFAULT_PAGE_SIZE, AlreadyExists, InsufficientStock, InventoryService, NotFound

_request_ids = Counter()
SKU = r"(?P<sku>[A-Za-z0-9-]+)"


@dataclass
class Response:
    status: int
    body: dict | list
    headers: dict = field(default_factory=dict)


class InventoryAPI:
    def __init__(self, service: InventoryService):
        self.service = service
        routes = [
            ("GET", "/products", self.list_products),
            ("POST", "/products", self.create_product),
            ("GET", "/products/search", self.search_products),
            ("GET", "/products/low-stock", self.low_stock),
            ("GET", f"/products/{SKU}", self.get_product),
            ("POST", f"/products/{SKU}/reserve", self.reserve),
            ("POST", f"/products/{SKU}/restock", self.restock),
        ]
        self._routes = [(method, re.compile(f"^{path}$"), handler) for method, path, handler in routes]

    def handle(
        self, method: str, url: str, body: dict | None = None, headers: dict | None = None
    ) -> Response:
        headers = dict(headers or {})
        request_id = headers.get("x-request-id") or f"req-{_request_ids.increment()}"
        parts = urlsplit(url)
        query = {key: values[-1] for key, values in parse_qs(parts.query).items()}

        try:
            response = self._dispatch(method.upper(), parts.path, query, body)
        except ValidationError as exc:
            response = Response(400, {"error": str(exc)})
        except NotFound as exc:
            response = Response(404, {"error": f"unknown sku: {exc}"})
        except AlreadyExists as exc:
            response = Response(409, {"error": str(exc)})
        except InsufficientStock as exc:
            response = Response(409, {"error": str(exc), "available": exc.available})
        except Exception:  # never leak a traceback to the client
            response = Response(500, {"error": "internal error"})

        response.headers["x-request-id"] = request_id
        return response

    def _dispatch(self, method: str, path: str, query: dict, body: dict | None) -> Response:
        allowed = set()
        for route_method, pattern, handler in self._routes:
            match = pattern.match(path)
            if not match:
                continue
            if route_method == method:
                return handler(query, body, **match.groupdict())
            allowed.add(route_method)
        if allowed:
            return Response(405, {"error": "method not allowed", "allowed": sorted(allowed)})
        return Response(404, {"error": f"no route for {path}"})

    # --- handlers ---------------------------------------------------------

    def list_products(self, query: dict, body: dict | None) -> Response:
        page = _int_param(query, "page", 1)
        size = _int_param(query, "size", DEFAULT_PAGE_SIZE)
        return Response(200, self.service.page(page, size, sort=query.get("sort", "sku")))

    def create_product(self, query: dict, body: dict | None) -> Response:
        product = self.service.create(parse_product(body))
        return Response(201, product.to_dict())

    def search_products(self, query: dict, body: dict | None) -> Response:
        results = self.service.search(query.get("q", ""))
        return Response(200, [p.to_dict() for p in results])

    def low_stock(self, query: dict, body: dict | None) -> Response:
        if "threshold" in query:
            products = self.service.low_stock(_int_param(query, "threshold", 0))
        else:
            products = self.service.low_stock()
        return Response(200, [p.to_dict() for p in products])

    def get_product(self, query: dict, body: dict | None, sku: str) -> Response:
        return Response(200, self.service.get(sku).to_dict())

    def reserve(self, query: dict, body: dict | None, sku: str) -> Response:
        product = self.service.reserve(sku, _quantity(body))
        return Response(200, product.to_dict())

    def restock(self, query: dict, body: dict | None, sku: str) -> Response:
        product = self.service.restock(sku, _quantity(body))
        return Response(200, product.to_dict())


def _int_param(query: dict, name: str, default: int) -> int:
    raw = query.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValidationError(f"{name} must be an integer") from None


def _quantity(body: dict | None) -> int:
    if not body or "quantity" not in body:
        raise ValidationError("body must include quantity")
    return body["quantity"]
