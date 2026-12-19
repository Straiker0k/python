"""Модели данных сервиса заказа товаров для розничных сетей."""
import secrets
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


# ---------------------------------------------------------------------------
# Пользователь
# ---------------------------------------------------------------------------
class UserManager(BaseUserManager):
    """Менеджер пользователей, где логином является email."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Email обязателен")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Суперпользователь должен иметь is_staff=True")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Суперпользователь должен иметь is_superuser=True")
        return self._create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Пользователь сервиса (покупатель — менеджер торговой сети или поставщик)."""

    email = models.EmailField("Email", unique=True)
    first_name = models.CharField("Имя", max_length=150, blank=True)
    last_name = models.CharField("Фамилия", max_length=150, blank=True)
    patronymic = models.CharField("Отчество", max_length=150, blank=True)
    company = models.CharField("Компания", max_length=255, blank=True)
    position = models.CharField("Должность", max_length=255, blank=True)
    phone = models.CharField("Телефон", max_length=32, blank=True)

    is_active = models.BooleanField("Активен", default=False)
    is_staff = models.BooleanField("Персонал", default=False)
    date_joined = models.DateTimeField("Дата регистрации", default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        verbose_name = "Пользователь"
        verbose_name_plural = "Пользователи"
        ordering = ("email",)

    def __str__(self):
        return self.email

    @property
    def full_name(self) -> str:
        return " ".join(
            part for part in (self.last_name, self.first_name, self.patronymic) if part
        ) or self.email


# ---------------------------------------------------------------------------
# Магазин, категория, товар
# ---------------------------------------------------------------------------
def generate_token() -> str:
    return secrets.token_hex(16)


class Shop(models.Model):
    """Магазин (поставщик). Товары загружаются из YAML-файла или по url."""

    STATE_ON = "on"
    STATE_OFF = "off"
    STATE_CHOICES = [
        (STATE_ON, "Приём заказов включён"),
        (STATE_OFF, "Приём заказов выключен"),
    ]

    name = models.CharField("Название", max_length=255, unique=True)
    url = models.URLField("URL файла с прайсом", blank=True)
    filename = models.CharField(
        "Имя файла", max_length=255, blank=True,
        help_text="Имя YAML-файла в каталоге data/ (например, shop1.yaml)",
    )
    state = models.CharField(
        "Статус приёма заказов", max_length=3, choices=STATE_CHOICES, default=STATE_ON
    )
    token = models.CharField(
        "Токен для API поставщика", max_length=64, unique=True, default=generate_token,
        editable=False,
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="Пользователь-поставщик",
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name="shops",
    )

    class Meta:
        verbose_name = "Магазин"
        verbose_name_plural = "Магазины"
        ordering = ("name",)

    def __str__(self):
        return self.name

    @property
    def is_accepting_orders(self) -> bool:
        return self.state == self.STATE_ON

    def get_products(self):
        """Все товары магазина (ProductInfo)."""
        return self.product_infos.select_related("product", "product__category")

    def get_categories(self):
        return self.categories.all()


class Category(models.Model):
    """Категория товаров (без вложенности). Связана с магазинами через m2m."""

    name = models.CharField("Название", max_length=255)
    external_id = models.PositiveIntegerField("ID в файле импорта", null=True, blank=True)
    shops = models.ManyToManyField(Shop, verbose_name="Магазины", related_name="categories", blank=True)

    class Meta:
        verbose_name = "Категория"
        verbose_name_plural = "Категории"
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(fields=("name", "external_id"),
                                    name="unique_category_name_external_id"),
        ]

    def __str__(self):
        return self.name

    @property
    def product_count(self) -> int:
        return self.products.count()


class Product(models.Model):
    """Товар (обобщённая карточка, объединяющая предложения разных магазинов)."""

    name = models.CharField("Наименование", max_length=255)
    category = models.ForeignKey(
        Category, verbose_name="Категория", on_delete=models.CASCADE,
        related_name="products",
    )
    description = models.TextField("Описание", blank=True)

    class Meta:
        verbose_name = "Товар"
        verbose_name_plural = "Товары"
        ordering = ("name",)

    def __str__(self):
        return self.name

    def get_product_info(self, shop: Shop | None = None) -> dict[str, "ProductInfo"]:
        """Информация о товаре по магазинам: {shop_id: ProductInfo}.

        Если передан ``shop`` — вернуть только данные этого магазина.
        """
        qs = self.product_infos.select_related("shop")
        if shop is not None:
            qs = qs.filter(shop=shop)
            info = qs.first()
            return {shop.id: info} if info else {}
        return {
            info.shop_id: info
            for info in qs.order_by("shop_id", "price", "id")
        }

    @property
    def shops(self):
        return Shop.objects.filter(product_infos__product=self)


class ProductInfo(models.Model):
    """Предложение товара в конкретном магазине: цена, количество."""

    product = models.ForeignKey(
        Product, verbose_name="Товар", on_delete=models.CASCADE,
        related_name="product_infos",
    )
    shop = models.ForeignKey(
        Shop, verbose_name="Магазин", on_delete=models.CASCADE,
        related_name="product_infos",
    )
    external_id = models.PositiveBigIntegerField("ID товара в магазине", null=True, blank=True)
    model = models.CharField("Модель", max_length=255, blank=True)
    name = models.CharField("Наименование у поставщика", max_length=255)
    quantity = models.PositiveIntegerField("Количество", default=0)
    price = models.DecimalField(
        "Цена", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0"))]
    )
    price_rrc = models.DecimalField(
        "Рекомендованная розничная цена", max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))], default=Decimal("0"),
    )

    class Meta:
        verbose_name = "Информация о товаре"
        verbose_name_plural = "Информация о товарах"
        ordering = ("product__name", "price")
        constraints = [
            models.UniqueConstraint(
                fields=("shop", "external_id"),
                condition=models.Q(external_id__isnull=False),
                name="unique_product_info_shop_external_id",
            ),
        ]

    def __str__(self):
        return f"{self.name} — {self.shop} ({self.price} ₽)"

    @property
    def price_with_discount(self) -> Decimal:
        return self.price

    def get_parameters(self) -> dict[str, str]:
        return {
            pp.parameter.name: pp.value
            for pp in self.product_parameters.select_related("parameter")
        }


class Parameter(models.Model):
    """Настраиваемая характеристика товара."""

    name = models.CharField("Название характеристики", max_length=255, unique=True)

    class Meta:
        verbose_name = "Характеристика"
        verbose_name_plural = "Характеристики"
        ordering = ("name",)

    def __str__(self):
        return self.name


class ProductParameter(models.Model):
    """Значение характеристики для конкретного предложения магазина."""

    product_info = models.ForeignKey(
        ProductInfo, verbose_name="Информация о товаре", on_delete=models.CASCADE,
        related_name="product_parameters",
    )
    parameter = models.ForeignKey(
        Parameter, verbose_name="Характеристика", on_delete=models.CASCADE,
        related_name="product_parameters",
    )
    value = models.CharField("Значение", max_length=255)

    class Meta:
        verbose_name = "Значение характеристики"
        verbose_name_plural = "Значения характеристик"
        constraints = [
            models.UniqueConstraint(
                fields=("product_info", "parameter"),
                name="unique_product_parameter",
            ),
        ]

    def __str__(self):
        return f"{self.parameter}: {self.value}"


# ---------------------------------------------------------------------------
# Контакты, заказы
# ---------------------------------------------------------------------------
class Contact(models.Model):
    """Контакт пользователя: телефон (1 запись) или адрес доставки (до 5 записей)."""

    TYPE_PHONE = "phone"
    TYPE_ADDRESS = "address"
    TYPE_CHOICES = [
        (TYPE_PHONE, "Телефон"),
        (TYPE_ADDRESS, "Адрес"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="Пользователь",
        on_delete=models.CASCADE, related_name="contacts",
    )
    type = models.CharField("Тип", max_length=16, choices=TYPE_CHOICES)
    value = models.CharField("Значение", max_length=500, blank=True)

    # Структурированный адрес (для type == address)
    city = models.CharField("Город", max_length=255, blank=True)
    street = models.CharField("Улица", max_length=255, blank=True)
    house = models.CharField("Дом", max_length=32, blank=True)
    building = models.CharField("Корпус", max_length=32, blank=True)
    structure = models.CharField("Строение", max_length=32, blank=True)
    apartment = models.CharField("Квартира", max_length=32, blank=True)

    class Meta:
        verbose_name = "Контакт"
        verbose_name_plural = "Контакты"
        ordering = ("id",)

    def __str__(self):
        return f"{self.get_type_display()}: {self.full_value}"

    @property
    def full_address(self) -> str:
        parts = []
        if self.city:
            parts.append(f"г. {self.city}")
        if self.street:
            parts.append(f"ул. {self.street}")
        if self.house:
            parts.append(f"д. {self.house}")
        if self.building:
            parts.append(f"корп. {self.building}")
        if self.structure:
            parts.append(f"стр. {self.structure}")
        if self.apartment:
            parts.append(f"кв. {self.apartment}")
        return ", ".join(parts)

    @property
    def full_value(self) -> str:
        if self.type == self.TYPE_ADDRESS:
            return self.full_address or self.value
        return self.value

    def save(self, *args, **kwargs):
        if self.type == self.TYPE_ADDRESS:
            self.value = self.full_address or self.value
        super().save(*args, **kwargs)


class Order(models.Model):
    """Заказ пользователя."""

    STATUS_BASKET = "basket"
    STATUS_NEW = "new"
    STATUS_CONFIRMED = "confirmed"
    STATUS_ASSEMBLED = "assembled"
    STATUS_SENT = "sent"
    STATUS_DELIVERED = "delivered"
    STATUS_CANCELED = "canceled"
    STATUS_CHOICES = [
        (STATUS_BASKET, "Корзина"),
        (STATUS_NEW, "Новый"),
        (STATUS_CONFIRMED, "Подтверждён"),
        (STATUS_ASSEMBLED, "Собран"),
        (STATUS_SENT, "Отправлен"),
        (STATUS_DELIVERED, "Доставлен"),
        (STATUS_CANCELED, "Отменён"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="Пользователь",
        on_delete=models.CASCADE, related_name="orders",
    )
    dt = models.DateTimeField("Дата и время", default=timezone.now)
    status = models.CharField(
        "Статус", max_length=16, choices=STATUS_CHOICES, default=STATUS_NEW
    )
    # Контакт-адрес доставки
    contact = models.ForeignKey(
        Contact, verbose_name="Адрес доставки", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="orders",
    )
    phone = models.CharField("Телефон", max_length=32, blank=True)
    # Данные получателя на момент заказа
    recipient_last_name = models.CharField("Фамилия получателя", max_length=150, blank=True)
    recipient_first_name = models.CharField("Имя получателя", max_length=150, blank=True)
    recipient_patronymic = models.CharField("Отчество получателя", max_length=150, blank=True)
    recipient_email = models.EmailField("Email получателя", blank=True)

    class Meta:
        verbose_name = "Заказ"
        verbose_name_plural = "Заказы"
        ordering = ("-dt", "-id")

    def __str__(self):
        return f"Заказ №{self.pk} ({self.get_status_display()})"

    @property
    def total_sum(self) -> Decimal:
        return sum((item.sum for item in self.items.all()), Decimal("0"))

    @property
    def delivery_cost(self) -> Decimal:
        shops = {item.shop_id for item in self.items.all()}
        if not shops:
            return Decimal("0")
        extra = max(len(shops) - 1, 0)
        return (settings.DELIVERY_BASE_COST
                + settings.DELIVERY_EXTRA_SHOP_COST * extra).quantize(Decimal("0.01"))

    @property
    def total(self) -> Decimal:
        return self.total_sum + self.delivery_cost

    @property
    def is_new(self) -> bool:
        return self.status == self.STATUS_NEW

    @property
    def recipient_full_name(self) -> str:
        return " ".join(
            p for p in (self.recipient_last_name, self.recipient_first_name,
                        self.recipient_patronymic) if p
        )


class OrderItem(models.Model):
    """Позиция заказа: товар из прайса магазина, количество и цена."""

    order = models.ForeignKey(
        Order, verbose_name="Заказ", on_delete=models.CASCADE, related_name="items"
    )
    product_info = models.ForeignKey(
        ProductInfo, verbose_name="Предложение товара", on_delete=models.PROTECT,
        related_name="order_items",
    )
    product = models.ForeignKey(
        Product, verbose_name="Товар", on_delete=models.PROTECT, related_name="order_items"
    )
    shop = models.ForeignKey(
        Shop, verbose_name="Магазин", on_delete=models.PROTECT, related_name="order_items"
    )
    quantity = models.PositiveIntegerField("Количество", validators=[MinValueValidator(1)])
    price = models.DecimalField("Цена", max_digits=12, decimal_places=2)

    class Meta:
        verbose_name = "Позиция заказа"
        verbose_name_plural = "Позиции заказов"
        constraints = [
            models.UniqueConstraint(fields=("order", "product_info"),
                                    name="unique_order_item"),
        ]

    def __str__(self):
        return f"{self.product} × {self.quantity}"

    @property
    def sum(self) -> Decimal:
        return self.price * self.quantity

    def save(self, *args, **kwargs):
        # Фиксируем наименование, магазин и цену на момент оформления заказа
        if self.product_info_id:
            self.shop_id = self.product_info.shop_id
            self.product_id = self.product_info.product_id
            if self.price is None:
                self.price = self.product_info.price
        super().save(*args, **kwargs)
