"""Celery-задачи: отправка писем и импорт товаров."""
import logging

from celery import shared_task
from django.core.mail import send_mail as django_send_mail

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def send_email(self, subject: str, message: str, recipient_list: list[str],
               from_email: str | None = None):
    """Отправить email. При ошибке SMTP задача повторяется (до 3 раз)."""
    if isinstance(recipient_list, str):
        recipient_list = [recipient_list]
    if not recipient_list:
        logger.warning("send_email: пустой список получателей, тема=%s", subject)
        return {"sent": 0}
    try:
        sent = django_send_mail(
            subject=subject,
            message=message,
            from_email=from_email,
            recipient_list=recipient_list,
            fail_silently=False,
        )
    except Exception as exc:  # ошибка SMTP/сети — повторить позже
        logger.exception("Не удалось отправить письмо «%s»", subject)
        raise self.retry(exc=exc)
    logger.info("Письмо «%s» отправлено получателям %s", subject, recipient_list)
    return {"sent": sent}


@shared_task(bind=True)
def do_import(self, shop_id: int | None = None, path: str | None = None,
              url: str | None = None):
    """Импорт товаров из YAML-файла (локального или по url).

    * ``shop_id`` — магазин, для которого выполняется импорт;
    * ``path`` — путь к локальному файлу (если не задан — берётся из
      атрибутов магазина: url / filename в каталоге data/);
    * ``url`` — адрес файла прайса (например, переданный поставщиком через
      POST /api/v1/partner/update).
    """
    from .models import Shop
    from .services.import_products import ImportError_, import_products

    if url:
        shop = Shop.objects.filter(pk=shop_id).first() if shop_id else None
        if shop is None:
            raise ValueError("Для импорта по url необходимо указать shop_id")
        result = import_products(shop, url=url)
        return result.as_dict()

    if path:
        shop = Shop.objects.filter(pk=shop_id).first() if shop_id else None
        result = import_products(shop, path=path)
        return result.as_dict()

    shops = Shop.objects.filter(pk=shop_id) if shop_id else Shop.objects.all()
    reports = []
    for shop in shops:
        try:
            result = import_products(shop)
            reports.append(result.as_dict())
        except ImportError_ as exc:
            logger.error("Импорт магазина «%s» не выполнен: %s", shop.name, exc)
            reports.append({"shop": shop.name, "error": str(exc)})
    return reports
