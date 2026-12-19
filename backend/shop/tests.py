"""Тесты backend-части сервиса заказа товаров для розничных сетей."""
from decimal import Decimal
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from .models import (
    Category,
    Contact,
    Order,
    OrderItem,
    Parameter,
    Product,
    ProductInfo,
    ProductParameter,
    Shop,
)
from .services.import_products import ImportError_, import_products
from .tasks import do_import

User = get_user_model()

SHOP1_FILE = settings.IMPORT_DATA_DIR / "shop1.yaml"

SHOP2_DATA = {
    "shop": "DNS",
    "categories": [{"id": 224, "name": "Смартфоны"}],
    "goods": [
        {
            "id": 1,
            "category": 224,
            "model": "apple/iphone/xs-max",
            "name": "Смартфон Apple iPhone XS Max 512GB (золотистый)",
            "price": 105000,
            "price_rrc": 110000,
            "quantity": 3,
            "parameters": {"Цвет": "золотистый", "Встроенная память (Гб)": 512},
        },
        {
            "id": 2,
            "category": 224,
            "model": "apple/iphone/xr",
            "name": "Смартфон Apple iPhone XR 256GB (красный)",
            "price": 67000,
            "price_rrc": 69990,
            "quantity": 2,
            "parameters": {"Цвет": "красный"},
        },
    ],
}


def import_base_data():
    """Импортирует shop1.yaml и данные второго магазина (DNS)."""
    report1 = import_products(path=SHOP1_FILE)
    report2 = import_products(data=SHOP2_DATA)
    return report1, report2


class ImportTests(TestCase):
    def test_import_from_file(self):
        report = import_products(path=SHOP1_FILE)
        self.assertEqual(report.shop, "Связной")
        self.assertEqual(report.categories_created, 3)
        self.assertEqual(report.products_created, 4)
        self.assertEqual(report.parameters_created, 4)
        self.assertEqual(report.errors, [])

        self.assertEqual(Shop.objects.count(), 1)
        self.assertEqual(Category.objects.count(), 3)
        self.assertEqual(Product.objects.count(), 4)
        self.assertEqual(ProductInfo.objects.count(), 4)
        self.assertEqual(Parameter.objects.count(), 4)
        self.assertEqual(ProductParameter.objects.count(), 16)

        info = ProductInfo.objects.get(external_id=4216292)
        self.assertEqual(info.price, 110000)
        self.assertEqual(info.price_rrc, 116990)
        self.assertEqual(info.quantity, 14)
        self.assertEqual(info.model, "apple/iphone/xs-max")
        self.assertEqual(info.get_parameters()["Цвет"], "золотистый")
        self.assertEqual(info.get_parameters()["Диагональ (дюйм)"], "6.5")
        self.assertIn(info.shop, info.product.category.shops.all())

    def test_import_is_idempotent(self):
        import_products(path=SHOP1_FILE)
        report = import_products(path=SHOP1_FILE)
        self.assertEqual(report.products_created, 0)
        self.assertEqual(report.products_updated, 4)
        self.assertEqual(ProductInfo.objects.count(), 4)
        self.assertEqual(ProductParameter.objects.count(), 16)

    def test_import_updates_price_and_quantity(self):
        import_products(path=SHOP1_FILE)
        data = {
            "shop": "Связной",
            "categories": [{"id": 224, "name": "Смартфоны"}],
            "goods": [{
                "id": 4216292, "category": 224, "model": "apple/iphone/xs-max",
                "name": "Смартфон Apple iPhone XS Max 512GB (золотистый)",
                "price": 99990, "price_rrc": 116990, "quantity": 1,
                "parameters": {"Цвет": "золотистый"},
            }],
        }
        import_products(data=data)
        info = ProductInfo.objects.get(external_id=4216292)
        self.assertEqual(info.price, 99990)
        self.assertEqual(info.quantity, 1)

    def test_import_two_shops_share_product(self):
        import_base_data()
        self.assertEqual(Shop.objects.count(), 2)
        self.assertEqual(Category.objects.count(), 3)
        product = Product.objects.get(name="Смартфон Apple iPhone XS Max 512GB (золотистый)")
        self.assertEqual(product.product_infos.count(), 2)
        self.assertEqual(set(product.get_product_info().keys()),
                         set(Shop.objects.values_list("id", flat=True)))

    def test_import_missing_file(self):
        with self.assertRaises(ImportError_):
            import_products(path="no_such_file.yaml")

    def test_management_command(self):
        from io import StringIO

        from django.core.management import call_command
        out = StringIO()
        call_command("import_products", str(SHOP1_FILE), stdout=out)
        self.assertIn("Связной", out.getvalue())
        self.assertEqual(ProductInfo.objects.count(), 4)

    def test_do_import_task(self):
        shop = Shop.objects.create(name="Связной", filename="shop1.yaml")
        result = do_import.delay(shop_id=shop.pk)
        self.assertTrue(result.successful())
        self.assertEqual(ProductInfo.objects.filter(shop=shop).count(), 4)

    def test_do_import_task_all_shops(self):
        Shop.objects.create(name="Связной", filename="shop1.yaml")
        do_import.delay()
        self.assertEqual(ProductInfo.objects.count(), 4)


class AuthAPITests(APITestCase):
    def test_register_confirm_login(self):
        url = reverse("shop-api:register")
        data = {
            "last_name": "Иванов", "first_name": "Иван", "patronymic": "Иванович",
            "email": "ivanov@example.com", "password": "secret123",
            "password_confirm": "secret123", "company": "Ромашка", "position": "Менеджер",
        }
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        user = User.objects.get(email="ivanov@example.com")
        self.assertFalse(user.is_active)
        self.assertEqual(user.company, "Ромашка")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("подтвержд", mail.outbox[0].subject.lower())

        # вход до подтверждения невозможен
        login = self.client.post(reverse("shop-api:login"),
                                 {"email": "ivanov@example.com", "password": "secret123"},
                                 format="json")
        self.assertEqual(login.status_code, status.HTTP_403_FORBIDDEN)

        # извлекаем токен из ссылки в письме
        body = mail.outbox[0].body
        token = body.split("token=")[1].split()[0]
        confirm = self.client.get(reverse("shop-api:register-confirm"), {"token": token})
        self.assertEqual(confirm.status_code, status.HTTP_200_OK, confirm.data)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(confirm.data["user"]["full_name"], "Иванов Иван Иванович")

        login = self.client.post(reverse("shop-api:login"),
                                 {"email": "ivanov@example.com", "password": "secret123"},
                                 format="json")
        self.assertEqual(login.status_code, status.HTTP_200_OK)
        self.assertIn("token", login.data)
        self.assertEqual(login.data["user"]["email"], "ivanov@example.com")

        # повторное использование токена не проходит
        again = self.client.get(reverse("shop-api:register-confirm"), {"token": token})
        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)

    def test_register_validation(self):
        url = reverse("shop-api:register")
        data = {
            "last_name": "Иванов", "first_name": "Иван", "email": "dup@example.com",
            "password": "secret123", "password_confirm": "other",
        }
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password_confirm", response.data)

        data = {**data, "email": "bad"}
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("email", response.data)

        data["email"] = "dup@example.com"
        data["password_confirm"] = "secret123"
        self.client.post(url, data, format="json")
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_login_wrong_password(self):
        User.objects.create_user(email="u@example.com", password="secret123", is_active=True)
        response = self.client.post(reverse("shop-api:login"),
                                    {"email": "u@example.com", "password": "wrong"},
                                    format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_password_reset(self):
        User.objects.create_user(email="u@example.com", password="secret123", is_active=True)
        response = self.client.post(reverse("shop-api:password-reset"),
                                    {"email": "u@example.com"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        token = mail.outbox[0].body.split("token=")[1].split()[0]
        response = self.client.post(
            reverse("shop-api:password-reset-confirm"),
            {"token": token, "password": "newpass456", "password_confirm": "newpass456"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        login = self.client.post(reverse("shop-api:login"),
                                 {"email": "u@example.com", "password": "newpass456"},
                                 format="json")
        self.assertEqual(login.status_code, status.HTTP_200_OK)
        # токен одноразовый
        response = self.client.post(
            reverse("shop-api:password-reset-confirm"),
            {"token": token, "password": "another789", "password_confirm": "another789"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class CatalogAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        import_base_data()

    def test_products_list(self):
        response = self.client.get(reverse("shop-api:products"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 4)
        first = response.data["results"][0]
        self.assertIn("product_infos", first)
        self.assertIn("min_price", first)

        infos = {pi["id"]: pi for p in response.data["results"] for pi in p["product_infos"]}
        self.assertTrue(all("shop" in pi and "parameters" in pi for pi in infos.values()))

    def test_products_filters(self):
        dns = Shop.objects.get(name="DNS")
        svyaznoy = Shop.objects.get(name="Связной")

        r = self.client.get(reverse("shop-api:products"), {"shop": dns.pk})
        self.assertEqual(r.data["count"], 2)

        r = self.client.get(reverse("shop-api:products"), {"shop": f"{dns.pk},{svyaznoy.pk}"})
        self.assertEqual(r.data["count"], 4)

        r = self.client.get(reverse("shop-api:products"), {"search": "XR"})
        self.assertEqual(r.data["count"], 3)

        category = Category.objects.get(external_id=1)
        r = self.client.get(reverse("shop-api:products"), {"category": category.pk})
        self.assertEqual(r.data["count"], 0)  # в категории нет импортированных товаров

        cat = Category.objects.get(external_id=224)
        r = self.client.get(reverse("shop-api:products"),
                            {"category": cat.pk, "max_price": 70000})
        self.assertEqual(r.data["count"], 3)

        r = self.client.get(reverse("shop-api:products"), {"ordering": "price"})
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        prices = [p["min_price"] for p in r.data["results"]]
        self.assertEqual(prices, sorted(prices, key=float))

    def test_product_detail(self):
        product = Product.objects.filter(product_infos__shop__name="DNS").first()
        response = self.client.get(reverse("shop-api:product-detail", args=[product.pk]))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], product.name)
        self.assertTrue(len(response.data["product_infos"]) >= 1)
        self.assertTrue(len(response.data["shops"]) >= 1)

    def test_categories_and_shops(self):
        r = self.client.get(reverse("shop-api:categories"))
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(len(r.data), 3)
        r = self.client.get(reverse("shop-api:shops"))
        self.assertEqual(len(r.data), 2)


class ShopScenarioAPITests(APITestCase):
    """Сквозной сценарий из ТЗ: регистрация → вход → корзина → заказ → email → заказы."""

    @classmethod
    def setUpTestData(cls):
        import_base_data()
        cls.svyaznoy = Shop.objects.get(name="Связной")
        cls.dns = Shop.objects.get(name="DNS")
        cls.info_iphone_sv = ProductInfo.objects.get(shop=cls.svyaznoy, external_id=4216292)
        cls.info_iphone_dns = ProductInfo.objects.get(shop=cls.dns, external_id=1)
        cls.info_xr_sv = ProductInfo.objects.get(shop=cls.svyaznoy, external_id=4216313)

    def _register_and_login(self, email="client@example.com"):
        self.client.post(reverse("shop-api:register"), {
            "last_name": "Петров", "first_name": "Пётр", "patronymic": "Петрович",
            "email": email, "password": "secret123", "password_confirm": "secret123",
            "company": "Сеть", "position": "Закупщик",
        }, format="json")
        token = mail.outbox[-1].body.split("token=")[1].split()[0]
        res = self.client.get(reverse("shop-api:register-confirm"), {"token": token})
        auth = res.data["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {auth}")
        return auth

    def test_cart_multiple_shops_and_order(self):
        self._register_and_login()
        mail.outbox.clear()

        # пустая корзина
        cart = self.client.get(reverse("shop-api:cart"))
        self.assertEqual(cart.status_code, status.HTTP_200_OK)
        self.assertEqual(cart.data["items"], [])
        self.assertEqual(cart.data["total"], Decimal("0.00"))

        # товар из первого магазина
        r = self.client.post(reverse("shop-api:cart"),
                             {"product_info_id": self.info_iphone_sv.pk, "quantity": 1},
                             format="json")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(len(r.data["items"]), 1)
        self.assertEqual(r.data["delivery_cost"], Decimal("500.00"))
        self.assertEqual(r.data["total"], Decimal("110500.00"))

        # тот же товар из другого магазина — другая цена, доставка дороже
        r = self.client.post(reverse("shop-api:cart"),
                             {"product_info_id": self.info_iphone_dns.pk, "quantity": 1},
                             format="json")
        self.assertEqual(len(r.data["items"]), 2)
        self.assertEqual(r.data["shops_count"], 2)
        self.assertEqual(r.data["delivery_cost"], Decimal("700.00"))
        self.assertEqual(r.data["total_sum"], Decimal("215000.00"))
        self.assertEqual(r.data["total"], Decimal("215700.00"))

        # изменение количества
        r = self.client.patch(reverse("shop-api:cart-item", args=[self.info_xr_sv.pk]),
                              {"quantity": 2}, format="json")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        r = self.client.patch(reverse("shop-api:cart-item", args=[self.info_xr_sv.pk]),
                              {"quantity": 3}, format="json")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(len(r.data["items"]), 3)

        # превышение остатка
        r = self.client.post(reverse("shop-api:cart"),
                             {"product_info_id": self.info_xr_sv.pk, "quantity": 100},
                             format="json")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

        # удаление позиции
        r = self.client.delete(reverse("shop-api:cart-item", args=[self.info_xr_sv.pk]))
        self.assertEqual(len(r.data["items"]), 2)

        # подтверждение заказа
        order_data = {
            "last_name": "Петров", "first_name": "Пётр", "patronymic": "Петрович",
            "email": "client@example.com", "phone": "+7 999 123-45-67",
            "address": {
                "city": "Москва", "street": "Тверская", "house": "10",
                "building": "2", "apartment": "15",
            },
        }
        r = self.client.post(reverse("shop-api:order-confirm"), order_data, format="json")
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        order_id = r.data["id"]
        self.assertEqual(r.data["status"], Order.STATUS_NEW)
        self.assertEqual(len(r.data["items"]), 2)
        self.assertEqual(r.data["total_sum"], str("215000.00"))
        self.assertEqual(r.data["delivery_cost"], str("700.00"))
        self.assertEqual(r.data["total"], str("215700.00"))
        self.assertIn("Тверская", r.data["address"]["full_address"])

        order = Order.objects.get(pk=order_id)
        self.assertEqual(order.items.count(), 2)
        self.assertEqual(OrderItem.objects.filter(order=order).count(), 2)
        # остатки списаны
        self.info_iphone_sv.refresh_from_db()
        self.info_iphone_dns.refresh_from_db()
        self.assertEqual(self.info_iphone_sv.quantity, 13)
        self.assertEqual(self.info_iphone_dns.quantity, 2)
        # контакты сохранены
        self.assertTrue(Contact.objects.filter(user=order.user, type="phone").exists())
        self.assertTrue(Contact.objects.filter(user=order.user, type="address").exists())

        # корзина очищена
        self.assertEqual(self.client.get(reverse("shop-api:cart")).data["items"], [])

        # письма: клиенту и администратору
        self.assertEqual(len(mail.outbox), 2)
        recipients = {tuple(m.to) for m in mail.outbox}
        self.assertIn(("client@example.com",), recipients)
        admin_subject = [m for m in mail.outbox if "Накладная" in m.subject][0]
        self.assertEqual(admin_subject.to, list(settings.ADMIN_ORDER_EMAIL))
        client_mail = [m for m in mail.outbox if "принят" in m.subject][0]
        self.assertIn(f"Заказ №{order_id}", client_mail.body)

        # «Спасибо за заказ»
        r = self.client.get(reverse("shop-api:order-thanks", args=[order_id]))
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(r.data["id"], order_id)
        self.assertIn(f"Номер вашего заказа: {order_id}", r.data["message"])

        # заказы и карточка заказа
        r = self.client.get(reverse("shop-api:orders"))
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(r.data["results"][0]["id"], order_id)
        r = self.client.get(reverse("shop-api:order-detail", args=[order_id]))
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(len(r.data["items"]), 2)
        self.assertEqual(r.data["recipient"]["full_name"], "Петров Пётр Петрович")
        self.assertEqual(r.data["phone"], "+7 999 123-45-67")

        # чужой пользователь не видит заказ
        self.client.credentials()
        self._register_and_login("other@example.com")
        r = self.client.get(reverse("shop-api:order-detail", args=[order_id]))
        self.assertEqual(r.status_code, status.HTTP_404_NOT_FOUND)
        r = self.client.get(reverse("shop-api:order-thanks", args=[order_id]))
        self.assertEqual(r.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.get(reverse("shop-api:orders")).data["count"], 0)

    def test_order_with_saved_address_and_empty_cart(self):
        self._register_and_login()
        # пустая корзина
        r = self.client.post(reverse("shop-api:order-confirm"), {
            "last_name": "П", "first_name": "П", "email": "client@example.com",
            "phone": "123", "address": {"city": "М", "street": "У", "house": "1"},
        }, format="json")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.post(reverse("shop-api:cart"),
                         {"product_info_id": self.info_iphone_sv.pk, "quantity": 1}, format="json")
        r = self.client.post(reverse("shop-api:contacts"), {
            "type": "address", "city": "Казань", "street": "Баумана", "house": "5",
            "apartment": "7",
        }, format="json")
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        address_id = r.data["id"]
        self.assertEqual(r.data["full_value"], "г. Казань, ул. Баумана, д. 5, кв. 7")

        r = self.client.post(reverse("shop-api:order-confirm"), {
            "last_name": "Петров", "first_name": "Пётр", "email": "client@example.com",
            "phone": "+79990000000", "address_id": address_id,
        }, format="json")
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        self.assertEqual(r.data["address"]["id"], address_id)

    def test_shop_off_temporarily_stops_orders(self):
        self._register_and_login()
        self.client.post(reverse("shop-api:cart"),
                         {"product_info_id": self.info_xr_sv.pk, "quantity": 1}, format="json")
        self.svyaznoy.state = Shop.STATE_OFF
        self.svyaznoy.save()
        r = self.client.post(reverse("shop-api:order-confirm"), {
            "last_name": "П", "first_name": "П", "email": "client@example.com",
            "phone": "123", "address": {"city": "М", "street": "У", "house": "1"},
        }, format="json")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Order.objects.count(), 0)

    def test_login_required_for_orders(self):
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("shop-api:orders")).status_code, 401)
        self.assertEqual(self.client.get(reverse("shop-api:order-detail", args=[1])).status_code, 401)
        self.assertEqual(
            self.client.post(reverse("shop-api:order-confirm"), {}, format="json").status_code, 401
        )


class PartnerAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        import_base_data()
        cls.svyaznoy = Shop.objects.get(name="Связной")
        cls.dns = Shop.objects.get(name="DNS")

    def test_state_get_and_post(self):
        r = self.client.get("/api/v1/partner/state", {"token": self.svyaznoy.token})
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(r.data, {"state": "on"})

        r = self.client.post("/api/v1/partner/state",
                             {"token": self.svyaznoy.token, "state": "off"}, format="json")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(r.data, {"state": "off"})
        self.svyaznoy.refresh_from_db()
        self.assertEqual(self.svyaznoy.state, "off")

        r = self.client.get("/api/v1/partner/state", {"token": "wrong"})
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

    def test_update_launches_import_task(self):
        from unittest import mock

        with mock.patch("shop.views.do_import.delay") as delay:
            r = self.client.post("/api/v1/partner/update", {
                "token": self.svyaznoy.token,
                "url": "https://partner-site.ru/files/price.yaml",
            }, format="json")
            self.assertEqual(r.status_code, status.HTTP_200_OK)
            delay.assert_called_once_with(
                shop_id=self.svyaznoy.pk, url="https://partner-site.ru/files/price.yaml"
            )

    def test_update_with_real_import(self):
        from unittest import mock

        with mock.patch("shop.services.import_products.load_yaml_from_url",
                        return_value=SHOP2_DATA):
            r = self.client.post("/api/v1/partner/update", {
                "token": self.dns.token,
                "url": "https://partner-site.ru/files/price.yaml",
            }, format="json")
            self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertTrue(ProductInfo.objects.filter(shop=self.dns, external_id=1).exists())

    def test_partner_orders(self):
        user = User.objects.create_user(email="c@example.com", password="secret123",
                                        is_active=True)
        order = Order.objects.create(user=user, status=Order.STATUS_NEW,
                                     recipient_email="c@example.com")
        info_sv = ProductInfo.objects.get(shop=self.svyaznoy, external_id=4216292)
        info_dns = ProductInfo.objects.get(shop=self.dns, external_id=1)
        OrderItem.objects.create(order=order, product_info=info_sv, quantity=3, price=300)
        OrderItem.objects.create(order=order, product_info=info_dns, quantity=2, price=450)

        r = self.client.get("/api/v1/partner/order", {"token": self.svyaznoy.token})
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(list(r.data["orders"].keys()), [str(order.pk)])

        r = self.client.get(f"/api/v1/partner/order/{order.pk}/",
                            {"token": self.svyaznoy.token})
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(r.data["id"], order.pk)
        self.assertEqual(r.data["state"], "new")
        self.assertEqual(r.data["total"], str("900.00"))
        self.assertEqual(len(r.data["items"]), 1)  # только товары этого поставщика
        item = r.data["items"][0]
        self.assertEqual(item["id"], 4216292)
        self.assertEqual(item["quantity"], "3.000")
        self.assertEqual(item["name"], info_sv.product.name)

        r = self.client.get(f"/api/v1/partner/order/{order.pk}/", {"token": self.dns.token})
        self.assertEqual(r.data["total"], str("900.00"))
        self.assertEqual(r.data["items"][0]["id"], 1)

        # заказа без товаров поставщика не видно
        other = Order.objects.create(user=user, status=Order.STATUS_NEW)
        OrderItem.objects.create(order=other, product_info=info_sv, quantity=1, price=10)
        r = self.client.get(f"/api/v1/partner/order/{other.pk}/", {"token": self.dns.token})
        self.assertEqual(r.status_code, status.HTTP_404_NOT_FOUND)


class AdminAndNotificationsTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        import_base_data()
        cls.svyaznoy = Shop.objects.get(name="Связной")
        cls.staff = User.objects.create_superuser(email="admin@example.com",
                                                  password="adminpass123")
        cls.client_user = User.objects.create_user(email="c@example.com",
                                                   password="secret123", is_active=True)
        info = ProductInfo.objects.get(shop=cls.svyaznoy, external_id=4216292)
        cls.order = Order.objects.create(
            user=cls.client_user, status=Order.STATUS_NEW, phone="123",
            recipient_last_name="Петров", recipient_first_name="Пётр",
            recipient_email="c@example.com",
        )
        OrderItem.objects.create(order=cls.order, product_info=info, quantity=1,
                                 price=info.price)
        cls.info = info

    def test_order_status_change_sends_email_to_client(self):
        self.client.force_authenticate(self.staff)
        mail.outbox.clear()
        r = self.client.patch(f"/api/v1/admin/orders/{self.order.pk}/",
                              {"status": "sent"}, format="json")
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        self.assertEqual(r.data["status"], "sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["c@example.com"])
        self.assertIn("Отправлен", mail.outbox[0].subject)

        # тот же статус повторно — письма нет
        self.client.patch(f"/api/v1/admin/orders/{self.order.pk}/",
                          {"status": "sent"}, format="json")
        self.assertEqual(len(mail.outbox), 1)

    def test_admin_api_requires_staff(self):
        self.client.force_authenticate(self.client_user)
        self.assertEqual(self.client.get("/api/v1/admin/orders/").status_code, 403)
        self.client.force_authenticate(self.staff)
        r = self.client.get("/api/v1/admin/orders/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["count"], 1)

    def test_admin_import_api(self):
        self.client.force_authenticate(self.staff)
        r = self.client.post("/api/v1/admin/import/", {"shop_id": self.svyaznoy.pk},
                             format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["status"], "ok")

    def test_django_admin_pages(self):
        self.client.force_login(self.staff)
        for url in [
            "/admin/",
            "/admin/shop/shop/",
            "/admin/shop/product/",
            "/admin/shop/productinfo/",
            "/admin/shop/order/",
            f"/admin/shop/order/{self.order.pk}/change/",
            "/admin/shop/shop/import-products/",
            "/admin/shop/user/",
            "/admin/shop/category/",
            "/admin/shop/parameter/",
            "/admin/shop/contact/",
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)

    def test_django_admin_order_action_notifies_client(self):
        self.client.force_login(self.staff)
        mail.outbox.clear()
        response = self.client.post("/admin/shop/order/", {
            "action": "mark_delivered",
            "_selected_action": [str(self.order.pk)],
        })
        self.assertEqual(response.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.STATUS_DELIVERED)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Доставлен", mail.outbox[0].subject)

    def test_django_admin_order_change_form(self):
        self.client.force_login(self.staff)
        mail.outbox.clear()
        data = {
            "status": "confirmed",
            "phone": "123",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "1",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-id": str(self.order.items.first().pk),
            "items-0-order": str(self.order.pk),
        }
        response = self.client.post(f"/admin/shop/order/{self.order.pk}/change/", data)
        self.assertEqual(response.status_code, 302, getattr(response, "context_data", None))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.STATUS_CONFIRMED)
        self.assertEqual(len(mail.outbox), 1)

    def test_django_admin_import_view_runs_task(self):
        from unittest import mock

        self.client.force_login(self.staff)
        with mock.patch("shop.admin.do_import.delay") as delay:
            response = self.client.post("/admin/shop/shop/import-products/", {
                "shop": self.svyaznoy.pk, "source": "filename", "value": "shop1.yaml",
            })
            self.assertEqual(response.status_code, 302)
            delay.assert_called_once_with(shop_id=self.svyaznoy.pk, path="shop1.yaml")


class SchemaTests(APITestCase):
    def test_openapi_schema(self):
        response = self.client.get("/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"openapi:", response.content)
