"""REST API сервиса заказа товаров для розничных сетей."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.db.models import Min, Q, Sum
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Category, Contact, Order, Product, ProductInfo, Shop
from .permissions import IsActiveUser
from .serializers import (
    AddressInputSerializer,
    CartItemInputSerializer,
    CartItemUpdateSerializer,
    CartSerializer,
    CategorySerializer,
    ContactSerializer,
    LoginSerializer,
    OrderConfirmSerializer,
    OrderSerializer,
    OrderShortSerializer,
    PartnerOrderDetailSerializer,
    PartnerStateSerializer,
    PartnerStateUpdateSerializer,
    PartnerTokenSerializer,
    PartnerUpdateSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    ProductDetailSerializer,
    ProductListSerializer,
    RegisterSerializer,
    ShopSerializer,
    TokenSerializer,
    UserSerializer,
)
from .services.cart import Cart, CartError
from .services.notifications import (
    send_password_reset,
    send_registration_confirmation,
)
from .services.orders import OrderError, confirm_order
from .tasks import do_import
from .utils import (
    build_confirmation_link,
    build_password_reset_link,
    email_confirmation_token,
    password_reset_token,
)

User = get_user_model()


def _serialize_cart(cart: Cart) -> dict:
    summary = cart.summary()
    return {
        "items": [
            {
                "product_info_id": line["product_info"].pk,
                "product_id": line["product"].pk,
                "product_name": line["product"].name,
                "product_info_name": line["product_info"].name,
                "model": line["product_info"].model,
                "shop_id": line["shop"].pk,
                "shop_name": line["shop"].name,
                "price": line["price"],
                "quantity": line["quantity"],
                "available": line["available"],
                "sum": line["sum"],
            }
            for line in summary["items"]
        ],
        "shops_count": summary["shops_count"],
        "total_sum": summary["total_sum"],
        "delivery_cost": summary["delivery_cost"],
        "total": summary["total"],
    }


# ===========================================================================
# Аутентификация: регистрация, вход, восстановление пароля
# ===========================================================================
class RegisterView(APIView):
    permission_classes = [AllowAny]
    serializer_class = RegisterSerializer

    @extend_schema(summary="Регистрация пользователя",
                   request=RegisterSerializer,
                   responses={201: UserSerializer})
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        link = build_confirmation_link(user)
        send_registration_confirmation(user, link)
        return Response(
            {
                "message": "Пользователь зарегистрирован. На указанный email "
                           "отправлено письмо с подтверждением регистрации.",
                "email": user.email,
            },
            status=status.HTTP_201_CREATED,
        )


class RegisterConfirmView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(summary="Подтверждение регистрации по токену из письма",
                   parameters=[OpenApiParameter("token", str, required=False)],
                   request=TokenSerializer, responses={200: TokenSerializer})
    def get(self, request):
        token = request.query_params.get("token", "")
        return self._confirm(token)

    @extend_schema(exclude=True)
    def post(self, request):
        token = request.data.get("token", "")
        return self._confirm(token)

    def _confirm(self, token: str):
        if not token:
            raise ValidationError({"token": "Токен не указан"})
        for user in User.objects.filter(is_active=False):
            if email_confirmation_token.check_token(user, token):
                user.is_active = True
                user.save(update_fields=["is_active"])
                auth_token, _ = Token.objects.get_or_create(user=user)
                return Response({
                    "message": "Email подтверждён. Теперь вы можете войти.",
                    "token": auth_token.key,
                    "user": UserSerializer(user).data,
                })
        raise ValidationError({"token": "Ссылка недействительна или уже использована"})


class LoginView(APIView):
    permission_classes = [AllowAny]
    serializer_class = LoginSerializer

    @extend_schema(summary="Вход (получение токена)",
                   request=LoginSerializer,
                   responses={200: UserSerializer})
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].strip().lower()
        password = serializer.validated_data["password"]

        user = User.objects.filter(email__iexact=email).first()
        if user and user.check_password(password) and not user.is_active:
            return Response(
                {"detail": "Email не подтверждён. Проверьте почту."},
                status=status.HTTP_403_FORBIDDEN,
            )
        user = authenticate(request, username=email, password=password)
        if user is None:
            return Response(
                {"detail": "Неверный email или пароль."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        token, _ = Token.objects.get_or_create(user=user)
        login(request, user)
        return Response({
            "token": token.key,
            "user": UserSerializer(user).data,
        })


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(summary="Выход (удаление токена)", request=None,
                   responses={200: None})
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        logout(request)
        return Response({"message": "Вы вышли из системы"})


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    serializer_class = PasswordResetRequestSerializer

    @extend_schema(summary="Запрос на восстановление пароля",
                   request=PasswordResetRequestSerializer)
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            send_password_reset(user, build_password_reset_link(user))
        # не раскрываем, существует ли пользователь
        return Response({
            "message": "Если пользователь с таким email зарегистрирован, "
                       "на него отправлено письмо со ссылкой для сброса пароля."
        })


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    serializer_class = PasswordResetConfirmSerializer

    @extend_schema(summary="Установка нового пароля по токену",
                   request=PasswordResetConfirmSerializer)
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data["token"]
        for user in User.objects.filter(is_active=True):
            if password_reset_token.check_token(user, token):
                user.set_password(serializer.validated_data["password"])
                user.save(update_fields=["password"])
                Token.objects.filter(user=user).delete()
                return Response({"message": "Пароль изменён. Войдите с новым паролем."})
        raise ValidationError({"token": "Ссылка недействительна или устарела"})


class ProfileView(APIView):
    permission_classes = [IsActiveUser]
    serializer_class = UserSerializer

    @extend_schema(summary="Профиль текущего пользователя",
                   responses={200: UserSerializer})
    def get(self, request):
        return Response(UserSerializer(request.user).data)


# ===========================================================================
# Каталог
# ===========================================================================
class CategoryListView(generics.ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = CategorySerializer
    pagination_class = None

    def get_queryset(self):
        qs = Category.objects.all()
        shop = self.request.query_params.get("shop")
        if shop:
            qs = qs.filter(shops__id=shop) if shop.isdigit() else qs.filter(shops__name__iexact=shop)
        return qs.distinct()


class ShopListView(generics.ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = ShopSerializer
    pagination_class = None

    def get_queryset(self):
        return Shop.objects.all()


@extend_schema_view(
    list=extend_schema(
        summary="Список товаров каталога",
        description="Фильтры: shop (id магазина или несколько через запятую), "
                    "category (id), search (поиск по наименованию), "
                    "min_price, max_price, in_stock=1, ordering (name, -name, price, -price).",
        parameters=[
            OpenApiParameter("shop", str, description="ID магазина(ов) через запятую", required=False),
            OpenApiParameter("category", int, description="ID категории", required=False),
            OpenApiParameter("search", str, description="Поиск по названию", required=False),
            OpenApiParameter("min_price", float, required=False),
            OpenApiParameter("max_price", float, required=False),
            OpenApiParameter("in_stock", bool, required=False),
            OpenApiParameter("ordering", str, required=False),
        ],
    ),
)
class ProductListView(generics.ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = ProductListSerializer

    def get_queryset(self):
        params = self.request.query_params
        qs = Product.objects.select_related("category").prefetch_related(
            "product_infos__shop", "product_infos__product_parameters__parameter"
        )
        shop = params.get("shop")
        if shop:
            shop_ids = [s.strip() for s in shop.split(",") if s.strip().isdigit()]
            if shop_ids:
                qs = qs.filter(product_infos__shop_id__in=shop_ids)
        category = params.get("category")
        if category:
            if category.isdigit():
                qs = qs.filter(category_id=int(category))
            else:
                qs = qs.filter(category__name__iexact=category)
        search = params.get("search")
        if search:
            qs = qs.filter(
                Q(name__icontains=search)
                | Q(description__icontains=search)
                | Q(product_infos__name__icontains=search)
                | Q(product_infos__model__icontains=search)
            )
        try:
            if params.get("min_price"):
                qs = qs.filter(product_infos__price__gte=Decimal(params["min_price"]))
            if params.get("max_price"):
                qs = qs.filter(product_infos__price__lte=Decimal(params["max_price"]))
        except InvalidOperation:
            raise ValidationError({"price": "Некорректное значение цены"})
        if params.get("in_stock") in {"1", "true", "True"}:
            qs = qs.filter(product_infos__quantity__gt=0)

        qs = qs.filter(
            product_infos__shop__state=Shop.STATE_ON
        ).distinct()

        ordering = params.get("ordering", "")
        if ordering in {"name", "-name", "id", "-id"}:
            qs = qs.order_by(ordering)
        elif ordering in {"price", "-price"}:
            qs = qs.annotate(_price=Min("product_infos__price")).order_by(ordering.replace("price", "_price"), "id")
        else:
            qs = qs.order_by("name", "id")
        return qs


@extend_schema(summary="Карточка товара")
class ProductDetailView(generics.RetrieveAPIView):
    permission_classes = [AllowAny]
    serializer_class = ProductDetailSerializer
    queryset = Product.objects.select_related("category").prefetch_related(
        "product_infos__shop", "product_infos__product_parameters__parameter",
    )


# ===========================================================================
# Корзина
# ===========================================================================
class CartView(APIView):
    permission_classes = [AllowAny]
    serializer_class = CartSerializer

    @extend_schema(summary="Содержимое корзины", responses={200: CartSerializer})
    def get(self, request):
        return Response(_serialize_cart(Cart(request.session)))

    @extend_schema(summary="Добавить товар в корзину",
                   request=CartItemInputSerializer, responses={200: CartSerializer})
    def post(self, request):
        serializer = CartItemInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        info = get_object_or_404(
            ProductInfo.objects.select_related("shop", "product"),
            pk=serializer.validated_data["product_info_id"],
        )
        cart = Cart(request.session)
        try:
            cart.add(info, serializer.validated_data["quantity"])
        except CartError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(_serialize_cart(cart))

    @extend_schema(summary="Очистить корзину", responses={200: CartSerializer})
    def delete(self, request):
        cart = Cart(request.session)
        cart.clear()
        return Response(_serialize_cart(cart))


class CartItemView(APIView):
    permission_classes = [AllowAny]
    serializer_class = CartItemUpdateSerializer

    @extend_schema(summary="Изменить количество товара в корзине",
                   request=CartItemUpdateSerializer, responses={200: CartSerializer})
    def patch(self, request, product_info_id: int):
        return self._update(request, product_info_id)

    @extend_schema(exclude=True)
    def put(self, request, product_info_id: int):
        return self._update(request, product_info_id)

    def _update(self, request, product_info_id):
        serializer = CartItemUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        info = get_object_or_404(ProductInfo.objects.select_related("shop"), pk=product_info_id)
        cart = Cart(request.session)
        try:
            cart.update(info, serializer.validated_data["quantity"])
        except CartError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(_serialize_cart(cart))

    @extend_schema(summary="Удалить товар из корзины", responses={200: CartSerializer})
    def delete(self, request, product_info_id: int):
        cart = Cart(request.session)
        cart.remove(product_info_id)
        return Response(_serialize_cart(cart))


# ===========================================================================
# Контакты пользователя
# ===========================================================================
class ContactListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsActiveUser]
    serializer_class = ContactSerializer
    pagination_class = None

    def get_queryset(self):
        return Contact.objects.filter(user=self.request.user)

    @extend_schema(summary="Сохранённые контакты (телефон и адреса)")
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(summary="Добавить контакт (адрес или телефон)",
                   request=ContactSerializer, responses={201: ContactSerializer})
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)

    def perform_create(self, serializer):
        contact_type = serializer.validated_data.get("type", Contact.TYPE_ADDRESS)
        if contact_type == Contact.TYPE_ADDRESS:
            if not all(serializer.validated_data.get(f) for f in ("city", "street", "house")):
                raise ValidationError(
                    {"detail": "Для адреса обязательны город, улица и дом"}
                )
            if Contact.objects.filter(user=self.request.user, type=Contact.TYPE_ADDRESS).count() >= 5:
                raise ValidationError({"detail": "Можно сохранить не более 5 адресов"})
            serializer.save(user=self.request.user, type=Contact.TYPE_ADDRESS)
        else:
            phone = serializer.validated_data.get("value", "")
            if not phone:
                raise ValidationError({"value": "Укажите телефон"})
            existing = Contact.objects.filter(
                user=self.request.user, type=Contact.TYPE_PHONE
            ).first()
            if existing:
                existing.value = phone
                existing.save(update_fields=["value"])
                serializer.instance = existing
            else:
                serializer.save(user=self.request.user, type=Contact.TYPE_PHONE, value=phone)


class ContactDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsActiveUser]
    serializer_class = ContactSerializer

    def get_queryset(self):
        return Contact.objects.filter(user=self.request.user)


# ===========================================================================
# Оформление и просмотр заказов
# ===========================================================================
class OrderConfirmView(APIView):
    permission_classes = [IsActiveUser]
    serializer_class = OrderConfirmSerializer

    @extend_schema(summary="Подтверждение заказа (оформление из корзины)",
                   request=OrderConfirmSerializer, responses={201: OrderSerializer})
    def post(self, request):
        serializer = OrderConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cart = Cart(request.session)
        try:
            order = confirm_order(request.user, serializer.validated_data, cart)
        except OrderError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)


class OrderThanksView(APIView):
    permission_classes = [IsActiveUser]
    serializer_class = OrderSerializer

    @extend_schema(summary="Страница «Спасибо за заказ»", responses={200: OrderSerializer})
    def get(self, request, pk: int):
        order = get_object_or_404(
            Order.objects.select_related("contact", "user").prefetch_related(
                "items__product", "items__product_info", "items__shop"
            ),
            pk=pk, user=request.user,
        )
        data = OrderSerializer(order).data
        data["message"] = (
            f"Номер вашего заказа: {order.pk}. Наш оператор свяжется с вами "
            "в ближайшее время для уточнения деталей заказа. "
            "Статус заказа вы можете посмотреть в разделе «Заказы»."
        )
        return Response(data)


class OrderListView(generics.ListAPIView):
    permission_classes = [IsActiveUser]
    serializer_class = OrderShortSerializer

    @extend_schema(summary="История заказов пользователя")
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return (
            Order.objects.filter(user=self.request.user)
            .exclude(status=Order.STATUS_BASKET)
            .prefetch_related("items")
        )


class OrderDetailView(generics.RetrieveAPIView):
    permission_classes = [IsActiveUser]
    serializer_class = OrderSerializer

    @extend_schema(summary="Детали заказа")
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return (
            Order.objects.filter(user=self.request.user)
            .exclude(status=Order.STATUS_BASKET)
            .select_related("contact", "user")
            .prefetch_related("items__product", "items__product_info", "items__shop")
        )


# ===========================================================================
# API поставщиков (partner)
# ===========================================================================
def _shop_by_token(token: str | None) -> Shop:
    if not token:
        raise ValidationError({"token": "Токен не указан"})
    shop = Shop.objects.filter(token=token).first()
    if shop is None:
        raise ValidationError({"token": "Неверный токен"})
    return shop


class PartnerUpdateView(APIView):
    permission_classes = [AllowAny]
    serializer_class = PartnerUpdateSerializer

    @extend_schema(summary="Сигнал поставщика на обновление прайса",
                   request=PartnerUpdateSerializer, responses={200: None})
    def post(self, request):
        serializer = PartnerUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        shop = _shop_by_token(serializer.validated_data["token"])
        url = serializer.validated_data["url"]
        # Импорт выполняется асинхронно (Celery-задача do_import)
        do_import.delay(shop_id=shop.pk, url=url)
        return Response({"status": "ok", "message": "Импорт прайса запущен"})


class PartnerStateView(APIView):
    permission_classes = [AllowAny]
    serializer_class = PartnerStateSerializer

    @extend_schema(summary="Статус приёма заказов магазином",
                   parameters=[OpenApiParameter("token", str, required=True)],
                   responses={200: PartnerStateUpdateSerializer})
    def get(self, request):
        serializer = PartnerTokenSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        shop = _shop_by_token(serializer.validated_data["token"])
        return Response({"state": shop.state})

    @extend_schema(summary="Включить/выключить приём заказов",
                   request=PartnerStateSerializer,
                   responses={200: PartnerStateUpdateSerializer})
    def post(self, request):
        serializer = PartnerStateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        shop = _shop_by_token(serializer.validated_data["token"])
        shop.state = serializer.validated_data["state"]
        shop.save(update_fields=["state"])
        return Response({"state": shop.state})


class PartnerOrderListView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(summary="Список заказов поставщика",
                   parameters=[OpenApiParameter("token", str, required=True)],
                   responses={200: None})
    def get(self, request):
        token = request.query_params.get("token")
        shop = _shop_by_token(token)
        orders = (
            Order.objects.filter(items__shop=shop)
            .exclude(status=Order.STATUS_BASKET)
            .distinct()
            .order_by("dt", "id")
        )
        return Response({
            "orders": {
                str(order.pk): order.dt.strftime("%Y-%m-%d %H:%M:%S")
                for order in orders
            }
        })


class PartnerOrderDetailView(APIView):
    permission_classes = [AllowAny]
    serializer_class = PartnerOrderDetailSerializer

    @extend_schema(summary="Состав заказа для поставщика",
                   parameters=[OpenApiParameter("token", str, required=True)],
                   responses={200: PartnerOrderDetailSerializer})
    def get(self, request, pk: int):
        token = request.query_params.get("token")
        shop = _shop_by_token(token)
        order = get_object_or_404(
            Order.objects.prefetch_related("items__product", "items__product_info")
            .filter(items__shop=shop).exclude(status=Order.STATUS_BASKET).distinct(),
            pk=pk,
        )
        serializer = PartnerOrderDetailSerializer(order, context={"shop": shop})
        return Response(serializer.data)


# ===========================================================================
# API админки склада (только для персонала)
# ===========================================================================
class AdminOrderListView(generics.ListAPIView):
    permission_classes = [IsAdminUser]
    serializer_class = OrderSerializer

    @extend_schema(summary="[Админка] Список всех заказов",
                   parameters=[OpenApiParameter("status", str, required=False)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs = (
            Order.objects.exclude(status=Order.STATUS_BASKET)
            .select_related("contact", "user")
            .prefetch_related("items__product", "items__product_info", "items__shop")
        )
        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs


class AdminOrderDetailView(APIView):
    permission_classes = [IsAdminUser]
    serializer_class = OrderSerializer

    def _get(self, pk):
        return get_object_or_404(
            Order.objects.select_related("contact", "user").prefetch_related(
                "items__product", "items__product_info", "items__shop"
            ),
            pk=pk,
        )

    @extend_schema(summary="[Админка] Детали заказа", responses={200: OrderSerializer})
    def get(self, request, pk):
        return Response(OrderSerializer(self._get(pk)).data)

    @extend_schema(summary="[Админка] Изменить статус заказа (клиенту уходит email)",
                   request=None, responses={200: OrderSerializer})
    def patch(self, request, pk):
        order = self._get(pk)
        new_status = (request.data or {}).get("status")
        valid = dict(Order.STATUS_CHOICES)
        if new_status not in valid or new_status == Order.STATUS_BASKET:
            raise ValidationError({"status": "Недопустимый статус"})
        order.status = new_status
        order.save(update_fields=["status"])  # сигнал отправит email клиенту
        return Response(OrderSerializer(order).data)


class AdminImportView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(summary="[Админка] Запустить импорт товаров (Celery do_import)",
                   request=None, responses={200: None})
    def post(self, request):
        shop_id = request.data.get("shop_id") or request.data.get("shop")
        path = request.data.get("path") or request.data.get("filename")
        url = request.data.get("url")
        shop = None
        if shop_id:
            shop = get_object_or_404(Shop, pk=shop_id)
        if not (shop or path or url):
            raise ValidationError({"detail": "Укажите shop_id / path / url"})
        if url and shop is None:
            raise ValidationError({"shop_id": "Для импорта по url укажите shop_id"})
        async_result = do_import.delay(
            shop_id=shop.pk if shop else None, path=path, url=url
        )
        return Response({
            "status": "ok",
            "message": "Задача импорта запущена",
            "task_id": getattr(async_result, "id", None),
        })
