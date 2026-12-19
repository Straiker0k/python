"""Админка сервиса: склады, каталог, заказы, запуск импорта через Celery."""
from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from .forms import ImportProductsForm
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
    User,
)
from .tasks import do_import

admin.site.site_header = "Сервис заказов для розничных сетей"
admin.site.site_title = "Сервис заказов"
admin.site.index_title = "Администрирование"


# ---------------------------------------------------------------------------
# Пользователи
# ---------------------------------------------------------------------------
class AdminUserCreationForm(forms.ModelForm):
    password1 = forms.CharField(label="Пароль", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Повтор пароля", widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ("email",)

    def clean_password2(self):
        if self.cleaned_data.get("password1") != self.cleaned_data.get("password2"):
            raise forms.ValidationError("Пароли не совпадают")
        return self.cleaned_data["password2"]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class ContactInline(admin.TabularInline):
    model = Contact
    extra = 0


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    add_form = AdminUserCreationForm
    list_display = ("email", "last_name", "first_name", "company", "is_active", "is_staff")
    list_filter = ("is_active", "is_staff", "is_superuser")
    search_fields = ("email", "last_name", "first_name", "company")
    ordering = ("email",)
    inlines = (ContactInline,)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Личные данные", {
            "fields": ("last_name", "first_name", "patronymic", "company",
                       "position", "phone"),
        }),
        ("Права", {
            "fields": ("is_active", "is_staff", "is_superuser", "groups",
                       "user_permissions"),
        }),
        ("Даты", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("email", "password1", "password2", "is_active", "is_staff"),
        }),
    )
    filter_horizontal = ("groups", "user_permissions")

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "groups" and Group.objects.filter(name="Поставщики").exists():
            pass
        return super().formfield_for_manytomany(db_field, request, **kwargs)


# ---------------------------------------------------------------------------
# Каталог
# ---------------------------------------------------------------------------
class ProductParameterInline(admin.TabularInline):
    model = ProductParameter
    extra = 1


class ProductInfoInline(admin.TabularInline):
    model = ProductInfo
    extra = 0
    show_change_link = True
    readonly_fields = ("external_id",)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "external_id", "product_count", "shops_list")
    search_fields = ("name",)
    filter_horizontal = ("shops",)

    @admin.display(description="Магазины")
    def shops_list(self, obj):
        return ", ".join(obj.shops.values_list("name", flat=True)) or "—"


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "shops_list")
    list_filter = ("category",)
    search_fields = ("name", "description")
    inlines = (ProductInfoInline,)

    @admin.display(description="Магазины")
    def shops_list(self, obj):
        return ", ".join(
            Shop.objects.filter(product_infos__product=obj).distinct()
            .values_list("name", flat=True)
        ) or "—"


@admin.register(ProductInfo)
class ProductInfoAdmin(admin.ModelAdmin):
    list_display = ("name", "product", "shop", "external_id", "price", "price_rrc",
                    "quantity")
    list_filter = ("shop", "product__category")
    search_fields = ("name", "model", "external_id")
    list_editable = ("price", "quantity")
    inlines = (ProductParameterInline,)


@admin.register(Parameter)
class ParameterAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


# ---------------------------------------------------------------------------
# Магазины и импорт
# ---------------------------------------------------------------------------
@admin.register(Shop)
class ShopAdmin(admin.ModelAdmin):
    list_display = ("name", "state", "filename", "url", "token", "import_link")
    list_filter = ("state",)
    search_fields = ("name",)
    readonly_fields = ("token", "import_link")
    fields = ("name", "url", "filename", "state", "user", "token", "import_link")
    change_form_template = "admin/shop/shop/change_form.html"

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "import-products/",
                self.admin_site.admin_view(self.import_products_view),
                name="shop_import_products",
            ),
        ]
        return custom + urls

    @admin.display(description="Импорт")
    def import_link(self, obj):
        url = reverse("admin:shop_import_products")
        if obj and obj.pk:
            url += f"?shop={obj.pk}"
        return format_html('<a class="button" href="{}">Импортировать товары</a>', url)

    def import_products_view(self, request):
        """Страница админки: форма запуска Celery-задачи do_import."""
        initial = {}
        if request.GET.get("shop"):
            initial["shop"] = request.GET["shop"]

        if request.method == "POST":
            form = ImportProductsForm(request.POST)
            if form.is_valid():
                shop = form.cleaned_data.get("shop")
                source = form.cleaned_data.get("source", "shop")
                value = form.cleaned_data.get("value", "")
                kwargs = {"shop_id": shop.pk if shop else None}
                if source in {"filename", "path"}:
                    kwargs["path"] = value
                elif source == "url":
                    kwargs["url"] = value
                try:
                    result = do_import.delay(**kwargs)
                    task_id = getattr(result, "id", None)
                    messages.success(
                        request,
                        "Задача импорта (do_import) поставлена в очередь Celery. "
                        f"ID задачи: {task_id}",
                    )
                except Exception as exc:  # noqa: BLE001
                    messages.error(request, f"Не удалось запустить импорт: {exc}")
                return redirect(reverse("admin:shop_import_products"))
        else:
            form = ImportProductsForm(initial=initial)

        context = {
            **self.admin_site.each_context(request),
            "title": "Импорт товаров",
            "form": form,
            "opts": self.model._meta,
            "shops": Shop.objects.all(),
        }
        return TemplateResponse(request, "admin/shop/import_products.html", context)


# ---------------------------------------------------------------------------
# Заказы
# ---------------------------------------------------------------------------
class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    readonly_fields = ("product_info", "product", "shop", "price", "quantity", "item_sum")

    @admin.display(description="Сумма")
    def item_sum(self, obj):
        return f"{obj.sum:.2f} ₽" if obj.pk else "—"

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "user_email", "dt", "status", "total_display", "shops_display")
    list_filter = ("status", "dt")
    search_fields = ("id", "user__email", "recipient_email", "recipient_last_name")
    inlines = (OrderItemInline,)
    readonly_fields = (
        "id", "user", "dt", "contact", "total_sum_display", "delivery_display",
        "total_display", "recipient_last_name", "recipient_first_name",
        "recipient_patronymic", "recipient_email",
    )
    fields = (
        ("id", "status"),
        ("user", "dt"),
        ("recipient_last_name", "recipient_first_name", "recipient_patronymic"),
        ("recipient_email", "phone"),
        "contact",
        ("total_sum_display", "delivery_display", "total_display"),
    )
    actions = ("mark_confirmed", "mark_assembled", "mark_sent", "mark_delivered",
               "mark_canceled")

    def has_add_permission(self, request):
        return False

    @admin.display(description="Email клиента")
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description="Сумма товаров")
    def total_sum_display(self, obj):
        return f"{obj.total_sum:.2f} ₽" if obj.pk else "—"

    @admin.display(description="Доставка")
    def delivery_display(self, obj):
        return f"{obj.delivery_cost:.2f} ₽" if obj.pk else "—"

    @admin.display(description="Итого")
    def total_display(self, obj):
        return f"{obj.total:.2f} ₽" if obj.pk else "—"

    @admin.display(description="Магазины")
    def shops_display(self, obj):
        return ", ".join(
            obj.items.values_list("shop__name", flat=True).distinct()
        ) or "—"

    def _set_status(self, request, queryset, new_status: str):
        """Сменить статус; сигнал post_save отправит клиенту email."""
        updated = 0
        for order in queryset.exclude(status=new_status):
            order.status = new_status
            order.save(update_fields=["status"])
            updated += 1
        self.message_user(
            request,
            f"Статус «{dict(Order.STATUS_CHOICES)[new_status]}» установлен "
            f"для заказов: {updated}. Клиенты уведомлены по email.",
            messages.SUCCESS,
        )

    @admin.action(description="Отметить как «Подтверждён»")
    def mark_confirmed(self, request, queryset):
        self._set_status(request, queryset, Order.STATUS_CONFIRMED)

    @admin.action(description="Отметить как «Собран»")
    def mark_assembled(self, request, queryset):
        self._set_status(request, queryset, Order.STATUS_ASSEMBLED)

    @admin.action(description="Отметить как «Отправлен»")
    def mark_sent(self, request, queryset):
        self._set_status(request, queryset, Order.STATUS_SENT)

    @admin.action(description="Отметить как «Доставлен»")
    def mark_delivered(self, request, queryset):
        self._set_status(request, queryset, Order.STATUS_DELIVERED)

    @admin.action(description="Отметить как «Отменён»")
    def mark_canceled(self, request, queryset):
        self._set_status(request, queryset, Order.STATUS_CANCELED)


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "type", "full_value")
    list_filter = ("type",)
    search_fields = ("user__email", "value")
