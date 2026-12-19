"""Импорт товаров (каталога магазина) из YAML-файла.

Формат файла (см. data/shop1.yaml)::

    shop: Связной
    categories:
      - id: 224
        name: Смартфоны
    goods:
      - id: 4216292
        category: 224
        model: apple/iphone/xs-max
        name: Смартфон Apple iPhone XS Max 512GB (золотистый)
        price: 110000
        price_rrc: 116990
        quantity: 14
        parameters:
          "Диагональ (дюйм)": 6.5
          "Цвет": золотистый
"""
from __future__ import annotations

import logging
import urllib.request
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml
from django.conf import settings
from django.db import transaction

from ..models import (
    Category,
    Parameter,
    Product,
    ProductInfo,
    ProductParameter,
    Shop,
)

logger = logging.getLogger(__name__)


class ImportError_(Exception):
    """Ошибка импорта (файл не найден, неверный формат и т.п.)."""


@dataclass
class ImportReport:
    shop: str = ""
    categories_created: int = 0
    categories_updated: int = 0
    products_created: int = 0
    products_updated: int = 0
    parameters_created: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _to_decimal(value: Any, field_name: str = "price") -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ImportError_(f"Некорректное значение {field_name}: {value!r}") from exc


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def load_yaml_from_path(path: str | Path) -> dict:
    path = Path(path)
    if not path.is_absolute():
        candidates = [
            Path.cwd() / path,
            settings.BASE_DIR / path,
            settings.IMPORT_DATA_DIR / path,
        ]
        found = next((c for c in candidates if c.exists()), None)
        path = found or candidates[-1]
    if not path.exists():
        raise ImportError_(f"Файл импорта не найден: {path}")
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except yaml.YAMLError as exc:
        raise ImportError_(f"Ошибка разбора YAML {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ImportError_(f"Файл {path} не содержит YAML-словарь")
    return data


def load_yaml_from_url(url: str, timeout: int = 15) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310
            raw = response.read()
    except Exception as exc:
        raise ImportError_(f"Не удалось скачать файл по url {url}: {exc}") from exc
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ImportError_(f"Ошибка разбора YAML по url {url}: {exc}") from exc
    if not isinstance(data, dict):
        raise ImportError_(f"Ресурс {url} не содержит YAML-словарь")
    return data


def import_products(shop: Shop | None = None, *, path: str | Path | None = None,
                    url: str | None = None, data: dict | None = None) -> ImportReport:
    """Загрузить каталог из YAML в модели Django.

    Источник данных (в порядке приоритета): ``data`` → ``url`` → ``path`` →
    атрибуты магазина (``shop.url`` / ``shop.filename``).
    Если ``shop`` не передан, магазин берётся/создаётся по полю ``shop`` файла.
    Все изменения выполняются в одной транзакции.
    """
    if data is None:
        if url is None and path is None:
            if shop is None:
                raise ImportError_("Не указан источник импорта")
            if shop.url:
                url = shop.url
            elif shop.filename:
                path = shop.filename
            else:
                raise ImportError_(
                    f"У магазина «{shop.name}» не заданы url или filename"
                )
        if url:
            data = load_yaml_from_url(url)
        else:
            data = load_yaml_from_path(path)

    report = ImportReport()
    with transaction.atomic():
        shop_name = (data.get("shop") or "").strip()
        if shop is None:
            if not shop_name:
                raise ImportError_("В файле импорта не указано имя магазина (shop)")
            shop, _ = Shop.objects.get_or_create(name=shop_name)
        elif shop_name and shop.name != shop_name:
            # имя магазина в файле является приоритетным
            existing = Shop.objects.filter(name=shop_name).exclude(pk=shop.pk).first()
            if existing is None:
                shop.name = shop_name
                shop.save(update_fields=["name"])
            else:
                shop = existing
        report.shop = shop.name

        categories: dict[Any, Category] = {}
        for cat in data.get("categories") or []:
            cat_id = cat.get("id")
            cat_name = (cat.get("name") or "").strip()
            if not cat_name:
                report.errors.append(f"Категория без имени (id={cat_id}) пропущена")
                continue
            category = None
            if cat_id is not None:
                category = Category.objects.filter(external_id=cat_id).first()
            if category is None:
                category = Category.objects.filter(name=cat_name).first()
            if category is None:
                category = Category.objects.create(name=cat_name, external_id=cat_id)
                report.categories_created += 1
            else:
                changed = False
                if cat_id is not None and category.external_id != cat_id:
                    category.external_id = cat_id
                    changed = True
                if category.name != cat_name:
                    category.name = cat_name
                    changed = True
                if changed:
                    category.save(update_fields=["name", "external_id"])
                    report.categories_updated += 1
            category.shops.add(shop)
            if cat_id is not None:
                categories[cat_id] = category
            categories[cat_name] = category

        for good in data.get("goods") or []:
            try:
                _import_good(shop, good, categories, report)
            except ImportError_ as exc:
                report.errors.append(str(exc))

    logger.info("Импорт «%s» завершён: %s", report.shop, report.as_dict())
    return report


def _import_good(shop: Shop, good: dict, categories: dict, report: ImportReport) -> None:
    cat_ref = good.get("category")
    category = categories.get(cat_ref)
    if category is None:
        # категория могла быть создана ранее при другом импорте
        if isinstance(cat_ref, int) or (isinstance(cat_ref, str) and cat_ref.isdigit()):
            category = Category.objects.filter(external_id=int(cat_ref)).first()
        else:
            category = Category.objects.filter(name=cat_ref).first()
    if category is None:
        raise ImportError_(
            f"Товар {good.get('name')!r}: категория {cat_ref!r} не найдена"
        )
    category.shops.add(shop)

    name = (good.get("name") or "").strip()
    if not name:
        raise ImportError_(f"Товар без наименования (id={good.get('id')}) пропущен")
    external_id = good.get("id")
    model = (good.get("model") or "").strip()
    price = _to_decimal(good.get("price"), "price")
    price_rrc = _to_decimal(good.get("price_rrc", good.get("price", 0)), "price_rrc")
    quantity = _to_int(good.get("quantity"), 0)

    product, created = Product.objects.get_or_create(
        name=name, category=category,
        defaults={"description": (good.get("description") or "").strip()},
    )
    if created:
        report.products_created += 1
    else:
        report.products_updated += 1

    lookup = {}
    if external_id is not None:
        lookup = {"shop": shop, "external_id": external_id}
    if lookup and ProductInfo.objects.filter(**lookup).exists():
        info = ProductInfo.objects.get(**lookup)
        info.product = product
        info.model = model
        info.name = name
        info.price = price
        info.price_rrc = price_rrc
        info.quantity = quantity
        info.save()
    elif external_id is None and ProductInfo.objects.filter(
        shop=shop, product=product, model=model, name=name
    ).exists():
        info = ProductInfo.objects.get(shop=shop, product=product, model=model, name=name)
        info.price = price
        info.price_rrc = price_rrc
        info.quantity = quantity
        info.save()
        if created:
            report.products_created -= 1
            report.products_updated += 1
    else:
        info = ProductInfo.objects.create(
            product=product, shop=shop, external_id=external_id, model=model,
            name=name, price=price, price_rrc=price_rrc, quantity=quantity,
        )

    # Характеристики
    params = good.get("parameters") or {}
    for param_name, value in params.items():
        parameter, p_created = Parameter.objects.get_or_create(name=str(param_name))
        if p_created:
            report.parameters_created += 1
        ProductParameter.objects.update_or_create(
            product_info=info, parameter=parameter,
            defaults={"value": str(value)},
        )


def import_all_shops() -> list[ImportReport]:
    """Импортировать все магазины, у которых задан filename или url."""
    reports = []
    for shop in Shop.objects.all():
        if not (shop.filename or shop.url):
            continue
        try:
            reports.append(import_products(shop))
        except ImportError_ as exc:
            logger.error("Импорт магазина «%s» не выполнен: %s", shop.name, exc)
            reports.append(ImportReport(shop=shop.name, errors=[str(exc)]))
    return reports
