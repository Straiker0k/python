"""Формирование и отправка уведомлений о заказах (через Celery-задачу send_email)."""
from __future__ import annotations

from django.conf import settings

from ..models import Order
from ..tasks import send_email


def build_order_details_text(order: Order) -> str:
    """Текст с деталями заказа: позиции, получатель, адрес, итоги."""
    lines = [f"Заказ №{order.pk} от {order.dt:%d.%m.%Y %H:%M}", ""]
    lines.append("Состав заказа:")
    for item in order.items.select_related("product", "shop", "product_info"):
        lines.append(
            f"  - {item.product_info.name} | {item.shop.name} | "
            f"{item.price} ₽ × {item.quantity} = {item.sum} ₽"
        )
    lines.append("")
    lines.append(f"Сумма товаров: {order.total_sum} ₽")
    lines.append(f"Стоимость доставки: {order.delivery_cost} ₽")
    lines.append(f"Итого: {order.total} ₽")
    lines.append("")
    lines.append("Получатель:")
    lines.append(f"  {order.recipient_full_name or order.user.full_name}")
    lines.append(f"  Email: {order.recipient_email or order.user.email}")
    lines.append(f"  Телефон: {order.phone or '-'}")
    lines.append("Адрес доставки:")
    lines.append(f"  {order.contact.full_value if order.contact else '-'}")
    lines.append("")
    lines.append(f"Статус: {order.get_status_display()}")
    return "\n".join(lines)


def send_order_confirmation(order: Order) -> None:
    """Письмо клиенту с подтверждением приёма заказа."""
    email = order.recipient_email or order.user.email
    subject = f"Заказ №{order.pk} принят"
    message = (
        f"Здравствуйте, {order.recipient_full_name or order.user.full_name}!\n\n"
        f"Спасибо за заказ №{order.pk}. Наш оператор свяжется с вами в ближайшее "
        "время для уточнения деталей заказа.\n"
        f"Статус заказа вы можете посмотреть в разделе «Заказы»: "
        f"{settings.SITE_URL}/api/v1/orders/{order.pk}/\n\n"
        f"{build_order_details_text(order)}\n"
    )
    send_email.delay(subject, message, [email])


def send_invoice_to_admin(order: Order) -> None:
    """Накладная на исполнение заказа — администратору сервиса."""
    subject = f"Накладная по заказу №{order.pk}"
    message = (
        "Поступил новый заказ, требуется исполнение.\n\n"
        f"{build_order_details_text(order)}\n\n"
        f"Клиент: {order.user.email}"
    )
    send_email.delay(subject, message, list(settings.ADMIN_ORDER_EMAIL))


def send_order_status_notification(order: Order) -> None:
    """Уведомление клиента об изменении статуса заказа."""
    subject = f"Статус заказа №{order.pk} изменён: {order.get_status_display()}"
    message = (
        f"Здравствуйте, {order.recipient_full_name or order.user.full_name}!\n\n"
        f"Статус вашего заказа №{order.pk} изменён на «{order.get_status_display()}».\n\n"
        f"{build_order_details_text(order)}\n"
    )
    send_email.delay(subject, message, [order.recipient_email or order.user.email])


def send_registration_confirmation(user, confirmation_link: str) -> None:
    subject = "Подтверждение регистрации"
    message = (
        f"Здравствуйте, {user.full_name}!\n\n"
        "Для завершения регистрации перейдите по ссылке:\n"
        f"{confirmation_link}\n\n"
        "Если вы не регистрировались на сервисе, просто проигнорируйте это письмо."
    )
    send_email.delay(subject, message, [user.email])


def send_password_reset(user, reset_link: str) -> None:
    subject = "Восстановление пароля"
    message = (
        f"Здравствуйте, {user.full_name}!\n\n"
        "Для сброса пароля перейдите по ссылке:\n"
        f"{reset_link}\n\n"
        "Если вы не запрашивали восстановление пароля, проигнорируйте это письмо."
    )
    send_email.delay(subject, message, [user.email])
