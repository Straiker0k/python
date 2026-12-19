"""Management-команда импорта товаров из YAML.

Примеры:
    python manage.py import_products                 # все магазины по их filename/url
    python manage.py import_products data/shop1.yaml # конкретный файл
    python manage.py import_products --shop "Связной" --url https://.../price.yaml
"""
from django.core.management.base import BaseCommand, CommandError

from shop.models import Shop
from shop.services.import_products import (
    ImportError_,
    import_all_shops,
    import_products,
)


class Command(BaseCommand):
    help = "Импорт товаров из YAML-файлов (data/shop1.yaml и т.п.) в базу данных"

    def add_arguments(self, parser):
        parser.add_argument("source", nargs="?", help="Путь к YAML-файлу")
        parser.add_argument("--shop", help="Имя существующего магазина")
        parser.add_argument("--shop-id", type=int, help="ID существующего магазина")
        parser.add_argument("--url", help="URL файла прайса")
        parser.add_argument("--filename", help="Имя файла в каталоге data/")

    def handle(self, *args, **options):
        shop = None
        if options.get("shop_id"):
            shop = Shop.objects.filter(pk=options["shop_id"]).first()
        elif options.get("shop"):
            shop = Shop.objects.filter(name=options["shop"]).first()
        if (options.get("shop") or options.get("shop_id")) and shop is None:
            raise CommandError("Магазин не найден")

        source = options.get("source")
        url = options.get("url")
        filename = options.get("filename")

        try:
            if not any((source, url, filename, shop)):
                reports = import_all_shops()
                if not reports:
                    shops = Shop.objects.all()
                    for s in shops:
                        reports.append(import_products(s))
            elif url:
                if shop is None:
                    raise CommandError("Для импорта по --url укажите --shop или --shop-id")
                reports = [import_products(shop, url=url)]
            else:
                reports = [import_products(shop, path=filename or source)]
        except ImportError_ as exc:
            raise CommandError(str(exc)) from exc

        for report in reports:
            self.stdout.write(
                self.style.SUCCESS(
                    f"[{report.shop}] категорий создано: {report.categories_created}, "
                    f"обновлено: {report.categories_updated}; товаров создано: "
                    f"{report.products_created}, обновлено: {report.products_updated}; "
                    f"характеристик создано: {report.parameters_created}"
                )
            )
            for error in report.errors:
                self.stdout.write(self.style.WARNING(f"  ! {error}"))
