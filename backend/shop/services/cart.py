"""Корзина покупателя. Хранится в сессии: {"<product_info_id>": quantity}."""
from __future__ import annotations

from decimal import Decimal

from django.conf import settings

from ..models import ProductInfo

CART_SESSION_KEY = "cart"


class CartError(Exception):
    pass


class Cart:
    """Обёртка над словарём корзины в сессии."""

    def __init__(self, session):
        self.session = session
        self._items: dict[str, int] = dict(session.get(CART_SESSION_KEY) or {})

    # -- изменение ---------------------------------------------------------
    def save(self):
        self.session[CART_SESSION_KEY] = {
            str(k): int(v) for k, v in self._items.items() if int(v) > 0
        }
        self.session.modified = True

    def add(self, product_info: ProductInfo, quantity: int = 1, replace: bool = False):
        if quantity <= 0:
            raise CartError("Количество должно быть положительным")
        key = str(product_info.pk)
        if product_info.quantity <= 0:
            raise CartError("Товара нет в наличии")
        if product_info.shop.state != product_info.shop.STATE_ON:
            raise CartError("Магазин временно не принимает заказы")
        current = self._items.get(key, 0)
        new_qty = quantity if replace else current + quantity
        if new_qty > product_info.quantity:
            raise CartError(
                f"Доступно только {product_info.quantity} шт. товара «{product_info.name}»"
            )
        self._items[key] = new_qty
        self.save()

    def update(self, product_info: ProductInfo, quantity: int):
        if quantity <= 0:
            self.remove(product_info.pk)
            return
        self.add(product_info, quantity, replace=True)

    def remove(self, product_info_id: int):
        self._items.pop(str(product_info_id), None)
        self.save()

    def clear(self):
        self._items = {}
        self.save()

    # -- чтение ------------------------------------------------------------
    @property
    def raw(self) -> dict[str, int]:
        return self._items

    def __len__(self):
        return len(self._items)

    def __bool__(self):
        return bool(self._items)

    def get_lines(self) -> list[dict]:
        """Строки корзины с актуальными ценами из ProductInfo."""
        ids = [int(k) for k in self._items]
        infos = {
            str(pi.pk): pi
            for pi in ProductInfo.objects.select_related(
                "product", "shop", "product__category"
            ).filter(pk__in=ids)
        }
        lines = []
        for key, qty in self._items.items():
            info = infos.get(key)
            if info is None:
                continue
            lines.append({
                "product_info": info,
                "product": info.product,
                "shop": info.shop,
                "price": info.price,
                "quantity": qty,
                "sum": info.price * qty,
                "available": info.quantity,
            })
        return lines

    def summary(self) -> dict:
        lines = self.get_lines()
        total_sum = sum((line["sum"] for line in lines), Decimal("0"))
        shops = {line["shop"].id for line in lines}
        if shops:
            delivery = (settings.DELIVERY_BASE_COST
                        + settings.DELIVERY_EXTRA_SHOP_COST * max(len(shops) - 1, 0))
        else:
            delivery = Decimal("0")
        delivery = delivery.quantize(Decimal("0.01"))
        return {
            "items": lines,
            "total_sum": total_sum,
            "delivery_cost": delivery,
            "total": total_sum + delivery,
            "shops_count": len(shops),
        }
