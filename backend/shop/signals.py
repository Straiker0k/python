"""Сигналы: уведомление клиента при изменении статуса заказа."""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from .models import Order
from .services.notifications import send_order_status_notification


@receiver(pre_save, sender=Order)
def remember_old_status(sender, instance: Order, **kwargs):
    instance._old_status = None
    if instance.pk:
        instance._old_status = (
            Order.objects.filter(pk=instance.pk)
            .values_list("status", flat=True)
            .first()
        )


@receiver(post_save, sender=Order)
def notify_status_change(sender, instance: Order, created: bool, **kwargs):
    old_status = getattr(instance, "_old_status", None)
    if created or old_status is None or old_status == instance.status:
        return
    # статус "корзина" — служебный, уведомления по нему не отправляются
    if Order.STATUS_BASKET in (old_status, instance.status):
        return
    send_order_status_notification(instance)
