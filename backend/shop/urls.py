"""Маршруты API v1."""
from django.urls import path

from . import views

app_name = "shop-api"

urlpatterns = [
    # --- Аутентификация ---------------------------------------------------
    path("register/", views.RegisterView.as_view(), name="register"),
    path("register/confirm/", views.RegisterConfirmView.as_view(), name="register-confirm"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("profile/", views.ProfileView.as_view(), name="profile"),
    path("password-reset/", views.PasswordResetRequestView.as_view(), name="password-reset"),
    path("password-reset/confirm/", views.PasswordResetConfirmView.as_view(),
         name="password-reset-confirm"),

    # --- Каталог ----------------------------------------------------------
    path("categories/", views.CategoryListView.as_view(), name="categories"),
    path("shops/", views.ShopListView.as_view(), name="shops"),
    path("products/", views.ProductListView.as_view(), name="products"),
    path("products/<int:pk>/", views.ProductDetailView.as_view(), name="product-detail"),

    # --- Корзина ----------------------------------------------------------
    path("cart/", views.CartView.as_view(), name="cart"),
    path("cart/<int:product_info_id>/", views.CartItemView.as_view(), name="cart-item"),

    # --- Контакты ---------------------------------------------------------
    path("contacts/", views.ContactListCreateView.as_view(), name="contacts"),
    path("contacts/<int:pk>/", views.ContactDetailView.as_view(), name="contact-detail"),

    # --- Заказы -----------------------------------------------------------
    path("order/confirm/", views.OrderConfirmView.as_view(), name="order-confirm"),
    path("order/thanks/<int:pk>/", views.OrderThanksView.as_view(), name="order-thanks"),
    path("orders/", views.OrderListView.as_view(), name="orders"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order-detail"),

    # --- API поставщиков --------------------------------------------------
    # (пути без завершающего слеша — как в спецификации API поставщиков)
    path("partner/update", views.PartnerUpdateView.as_view(), name="partner-update"),
    path("partner/state", views.PartnerStateView.as_view(), name="partner-state"),
    path("partner/order", views.PartnerOrderListView.as_view(), name="partner-orders"),
    path("partner/order/<int:pk>/", views.PartnerOrderDetailView.as_view(),
         name="partner-order-detail"),

    # --- API админки склада (staff) --------------------------------------
    path("admin/orders/", views.AdminOrderListView.as_view(), name="admin-orders"),
    path("admin/orders/<int:pk>/", views.AdminOrderDetailView.as_view(), name="admin-order-detail"),
    path("admin/import/", views.AdminImportView.as_view(), name="admin-import"),
]
