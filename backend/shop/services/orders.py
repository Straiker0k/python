"""Оформление заказа из корзины."""
from __future__ import annotations

from django.db import transaction
from django.db.models import F

from ..models import Contact, Order, OrderItem, ProductInfo
from .cart import Cart
from .notifications import send_invoice_to_admin, send_order_confirmation


class OrderError(Exception):
    pass


MAX_ADDRESSES_PER_USER = 5


def confirm_order(user, data: dict, cart: Cart) -> Order:
    """Создать заказ по данным формы подтверждения и очистить корзину.

    ``data`` — провалидированные данные OrderConfirmSerializer.
    """
    summary = cart.summary()
    lines = summary["items"]
    if not lines:
        raise OrderError("Корзина пуста")

    for line in lines:
        info: ProductInfo = line["product_info"]
        info.refresh_from_db(fields=["quantity", "price"])
        if info.shop.state != info.shop.STATE_ON:
            raise OrderError(
                f"Магазин «{info.shop.name}» временно не принимает заказы"
            )
        if line["quantity"] > info.quantity:
            raise OrderError(
                f"Товара «{info.name}» в магазине «{info.shop.name}» осталось "
                f"только {info.quantity} шт."
            )

    with transaction.atomic():
        address_data = data.get("address")
        if address_data:
            address_count = Contact.objects.filter(
                user=user, type=Contact.TYPE_ADDRESS
            ).count()
            if address_count >= MAX_ADDRESSES_PER_USER:
                # перезаписываем самый старый сохранённый адрес
                oldest = Contact.objects.filter(
                    user=user, type=Contact.TYPE_ADDRESS
                ).order_by("id").first()
                oldest.delete()
            contact = Contact.objects.create(
                user=user, type=Contact.TYPE_ADDRESS, **address_data
            )
        else:
            contact = Contact.objects.filter(
                pk=data.get("address_id"), user=user, type=Contact.TYPE_ADDRESS
            ).first()
            if contact is None:
                raise OrderError("Сохранённый адрес не найден")

        # телефон пользователя хранится одной записью
        phone = (data.get("phone") or "").strip()
        phone_contact = Contact.objects.filter(
            user=user, type=Contact.TYPE_PHONE
        ).first()
        if phone_contact:
            phone_contact.value = phone
            phone_contact.save(update_fields=["value"])
        elif phone:
            Contact.objects.create(user=user, type=Contact.TYPE_PHONE, value=phone)
        if user.phone != phone:
            user.phone = phone
            user.save(update_fields=["phone"])

        order = Order.objects.create(
            user=user,
            status=Order.STATUS_NEW,
            contact=contact,
            phone=phone,
            recipient_last_name=data.get("last_name", ""),
            recipient_first_name=data.get("first_name", ""),
            recipient_patronymic=data.get("patronymic", ""),
            recipient_email=data.get("email") or user.email,
        )
        for line in lines:
            info = line["product_info"]
            OrderItem.objects.create(
                order=order,
                product_info=info,
                quantity=line["quantity"],
                price=info.price,
            )
            ProductInfo.objects.filter(pk=info.pk).update(
                quantity=F("quantity") - line["quantity"]
            )

    cart.clear()
    order = Order.objects.select_related("contact", "user").prefetch_related(
        "items__product", "items__product_info", "items__shop"
    ).get(pk=order.pk)

    # уведомления уходят через Celery-задачу send_email
    send_order_confirmation(order)
    send_invoice_to_admin(order)
    return order
