"""Plain data objects shared by the store, service and API layers."""

from __future__ import annotations

from dataclasses import dataclass, field


class ValidationError(ValueError):
    """The request is malformed. The API turns this into a 400."""


@dataclass
class Product:
    sku: str
    name: str
    price_cents: int
    quantity: int = 0
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "sku": self.sku,
            "name": self.name,
            "price_cents": self.price_cents,
            "quantity": self.quantity,
            "tags": list(self.tags),
        }


def normalize_sku(raw: object) -> str:
    sku = str(raw).strip().upper()
    if not sku:
        raise ValidationError("sku cannot be empty")
    return sku


def parse_product(data: dict | None) -> Product:
    """Validate a JSON body and turn it into a Product."""
    if data is None:
        raise ValidationError("request body is required")

    missing = [key for key in ("sku", "name", "price_cents") if key not in data]
    if missing:
        raise ValidationError("missing fields: " + ", ".join(missing))

    price = data["price_cents"]
    if not isinstance(price, int) or price < 0:
        raise ValidationError("price_cents must be a non-negative integer")

    quantity = data.get("quantity", 0)
    if not isinstance(quantity, int) or quantity < 0:
        raise ValidationError("quantity must be a non-negative integer")

    tags = data.get("tags") or []
    if not all(isinstance(tag, str) for tag in tags):
        raise ValidationError("tags must be strings")

    return Product(
        sku=normalize_sku(data["sku"]),
        name=str(data["name"]).strip(),
        price_cents=price,
        quantity=quantity,
        tags=sorted({tag.strip().lower() for tag in tags if tag.strip()}),
    )
