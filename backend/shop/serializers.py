"""Сериализаторы REST API."""
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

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

User = get_user_model()


# ---------------------------------------------------------------------------
# Пользователь и аутентификация
# ---------------------------------------------------------------------------
class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)

    class Meta:
        model = User
        fields = (
            "id", "email", "first_name", "last_name", "patronymic", "full_name",
            "company", "position", "phone", "is_staff", "date_joined",
        )
        read_only_fields = fields


class RegisterSerializer(serializers.ModelSerializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=6, style={"input_type": "password"})
    password_confirm = serializers.CharField(write_only=True, style={"input_type": "password"})

    class Meta:
        model = User
        fields = (
            "last_name", "first_name", "patronymic", "email",
            "password", "password_confirm", "company", "position", "phone",
        )

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("Пользователь с таким email уже зарегистрирован")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({"password_confirm": "Пароли не совпадают"})
        if not attrs.get("first_name") or not attrs.get("last_name"):
            raise serializers.ValidationError(
                {"detail": "Имя и фамилия обязательны для заполнения"}
            )
        return attrs

    def create(self, validated_data):
        validated_data.pop("password_confirm")
        password = validated_data.pop("password")
        email = validated_data.pop("email")
        user = User.objects.create_user(email=email, password=password, **validated_data)
        user.is_active = False  # активируется после подтверждения email
        user.save(update_fields=["is_active"])
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField()
    password = serializers.CharField(write_only=True, min_length=6)
    password_confirm = serializers.CharField(write_only=True)

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({"password_confirm": "Пароли не совпадают"})
        return attrs


class TokenSerializer(serializers.Serializer):
    token = serializers.CharField()


# ---------------------------------------------------------------------------
# Каталог
# ---------------------------------------------------------------------------
class ShopSerializer(serializers.ModelSerializer):
    is_accepting_orders = serializers.BooleanField(read_only=True)

    class Meta:
        model = Shop
        fields = ("id", "name", "url", "filename", "state", "is_accepting_orders")


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("id", "name")


class ParameterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Parameter
        fields = ("id", "name")


class ProductParameterSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="parameter.name", read_only=True)

    class Meta:
        model = ProductParameter
        fields = ("name", "value")


class ProductInfoSerializer(serializers.ModelSerializer):
    shop = ShopSerializer(read_only=True)
    parameters = serializers.SerializerMethodField()

    class Meta:
        model = ProductInfo
        fields = (
            "id", "external_id", "model", "name", "shop", "quantity",
            "price", "price_rrc", "parameters",
        )

    def get_parameters(self, obj) -> dict[str, str]:
        return obj.get_parameters()


class ProductListSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    product_infos = ProductInfoSerializer(many=True, read_only=True)
    min_price = serializers.SerializerMethodField()
    max_price = serializers.SerializerMethodField()
    total_quantity = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = (
            "id", "name", "description", "category", "product_infos",
            "min_price", "max_price", "total_quantity",
        )

    def _prices(self, obj):
        infos = getattr(obj, "_prefetched_objects_cache", {}).get("product_infos")
        if infos is None:
            infos = list(obj.product_infos.all())
        return infos

    @extend_schema_field(serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True))
    def get_min_price(self, obj):
        prices = [i.price for i in self._prices(obj)]
        return min(prices) if prices else None

    @extend_schema_field(serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True))
    def get_max_price(self, obj):
        prices = [i.price for i in self._prices(obj)]
        return max(prices) if prices else None

    @extend_schema_field(serializers.IntegerField())
    def get_total_quantity(self, obj):
        return sum(i.quantity for i in self._prices(obj))


class ProductDetailSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    product_infos = ProductInfoSerializer(many=True, read_only=True)
    shops = ShopSerializer(many=True, read_only=True)

    class Meta:
        model = Product
        fields = ("id", "name", "description", "category", "shops", "product_infos")


# ---------------------------------------------------------------------------
# Корзина
# ---------------------------------------------------------------------------
class CartItemInputSerializer(serializers.Serializer):
    product_info_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1, default=1)


class CartItemUpdateSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=0)


class CartLineSerializer(serializers.Serializer):
    product_info_id = serializers.IntegerField()
    product_id = serializers.IntegerField()
    product_name = serializers.CharField()
    product_info_name = serializers.CharField()
    model = serializers.CharField()
    shop_id = serializers.IntegerField()
    shop_name = serializers.CharField()
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    quantity = serializers.IntegerField()
    available = serializers.IntegerField()
    sum = serializers.DecimalField(max_digits=14, decimal_places=2)


class CartSerializer(serializers.Serializer):
    items = CartLineSerializer(many=True)
    shops_count = serializers.IntegerField()
    total_sum = serializers.DecimalField(max_digits=14, decimal_places=2)
    delivery_cost = serializers.DecimalField(max_digits=12, decimal_places=2)
    total = serializers.DecimalField(max_digits=14, decimal_places=2)


# ---------------------------------------------------------------------------
# Контакты и заказы
# ---------------------------------------------------------------------------
class ContactSerializer(serializers.ModelSerializer):
    full_value = serializers.CharField(read_only=True)

    class Meta:
        model = Contact
        fields = (
            "id", "type", "value", "full_value", "city", "street", "house",
            "building", "structure", "apartment",
        )
        read_only_fields = ("id", "value", "full_value")
        extra_kwargs = {
            "type": {"required": False},
            "city": {"required": False},
            "street": {"required": False},
            "house": {"required": False},
            "building": {"required": False},
            "structure": {"required": False},
            "apartment": {"required": False},
        }


class AddressInputSerializer(serializers.Serializer):
    city = serializers.CharField(max_length=255)
    street = serializers.CharField(max_length=255)
    house = serializers.CharField(max_length=32)
    building = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    structure = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    apartment = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")


class OrderConfirmSerializer(serializers.Serializer):
    last_name = serializers.CharField(max_length=150)
    first_name = serializers.CharField(max_length=150)
    patronymic = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=32)
    address = AddressInputSerializer(required=False)
    address_id = serializers.IntegerField(required=False)

    def validate(self, attrs):
        if not attrs.get("address") and not attrs.get("address_id"):
            raise serializers.ValidationError(
                {"address": "Укажите новый адрес (address) или сохранённый (address_id)"}
            )
        return attrs


class OrderItemSerializer(serializers.ModelSerializer):
    product_id = serializers.IntegerField(source="product_info.product_id", read_only=True)
    product_info_id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(source="product.name", read_only=True)
    product_info_name = serializers.CharField(source="product_info.name", read_only=True)
    model = serializers.CharField(source="product_info.model", read_only=True)
    shop_id = serializers.IntegerField(read_only=True)
    shop_name = serializers.CharField(source="shop.name", read_only=True)
    sum = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = OrderItem
        fields = (
            "id", "product_id", "product_info_id", "name", "product_info_name",
            "model", "shop_id", "shop_name", "price", "quantity", "sum",
        )


class OrderShortSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    total_sum = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    delivery_cost = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    total = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    items_count = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = (
            "id", "dt", "status", "status_display", "items_count",
            "total_sum", "delivery_cost", "total",
        )

    def get_items_count(self, obj):
        return sum(i.quantity for i in obj.items.all())


class OrderSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    items = OrderItemSerializer(many=True, read_only=True)
    items_count = serializers.SerializerMethodField()
    total_sum = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    delivery_cost = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    total = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    recipient = serializers.SerializerMethodField()
    address = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = (
            "id", "dt", "status", "status_display", "recipient", "phone", "address",
            "items", "items_count", "total_sum", "delivery_cost", "total",
        )

    def get_items_count(self, obj):
        return sum(i.quantity for i in obj.items.all())

    def get_recipient(self, obj):
        return {
            "last_name": obj.recipient_last_name,
            "first_name": obj.recipient_first_name,
            "patronymic": obj.recipient_patronymic,
            "full_name": obj.recipient_full_name,
            "email": obj.recipient_email,
        }

    def get_address(self, obj):
        contact = obj.contact
        if contact is None:
            return None
        return {
            "id": contact.id,
            "full_address": contact.full_value,
            "city": contact.city,
            "street": contact.street,
            "house": contact.house,
            "building": contact.building,
            "structure": contact.structure,
            "apartment": contact.apartment,
        }


# ---------------------------------------------------------------------------
# API поставщиков (partner)
# ---------------------------------------------------------------------------
class PartnerTokenSerializer(serializers.Serializer):
    token = serializers.CharField()


class PartnerUpdateSerializer(serializers.Serializer):
    token = serializers.CharField()
    url = serializers.URLField()


class PartnerStateSerializer(serializers.Serializer):
    token = serializers.CharField()
    state = serializers.ChoiceField(choices=[Shop.STATE_ON, Shop.STATE_OFF])


class PartnerStateUpdateSerializer(serializers.Serializer):
    state = serializers.ChoiceField(choices=[Shop.STATE_ON, Shop.STATE_OFF])


class PartnerOrderItemSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source="product_info.external_id", read_only=True)
    name = serializers.CharField(source="product.name", read_only=True)
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, read_only=True)
    price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = OrderItem
        fields = ("id", "name", "quantity", "price")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if data.get("id") is None:
            data["id"] = instance.product_info_id
        return data


class PartnerOrderDetailSerializer(serializers.ModelSerializer):
    """Состав заказа с точки зрения поставщика: только его позиции."""

    total = serializers.SerializerMethodField()
    items = serializers.SerializerMethodField()
    state = serializers.CharField(source="status", read_only=True)

    class Meta:
        model = Order
        fields = ("id", "dt", "total", "state", "items")

    def _items(self, obj):
        shop = self.context.get("shop")
        qs = obj.items.select_related("product", "product_info").all()
        if shop is not None:
            qs = qs.filter(shop=shop)
        return qs

    def get_total(self, obj):
        total = sum((i.price * i.quantity for i in self._items(obj)), Decimal("0"))
        return f"{total:.2f}"

    def get_items(self, obj):
        return PartnerOrderItemSerializer(self._items(obj), many=True).data
