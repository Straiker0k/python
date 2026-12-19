"""Формы админки склада."""
from django import forms

from .models import Order, Shop

IMPORT_SOURCE_CHOICES = [
    ("shop", "По настройкам магазина (filename / url)"),
    ("filename", "Файл из каталога data/"),
    ("path", "Путь к файлу на диске"),
    ("url", "URL файла прайса"),
]


class ImportProductsForm(forms.Form):
    """Форма запуска Celery-задачи do_import из админки."""

    shop = forms.ModelChoiceField(
        label="Магазин", queryset=Shop.objects.all(), required=False,
        help_text="Если не выбран — импортируются все магазины с настроенным файлом.",
    )
    source = forms.ChoiceField(
        label="Источник", choices=IMPORT_SOURCE_CHOICES, initial="shop", required=False,
    )
    value = forms.CharField(
        label="Файл / путь / URL", max_length=500, required=False,
        help_text="Для источника «файл из data/» укажите, например, shop1.yaml",
    )

    def clean(self):
        data = super().clean()
        shop = data.get("shop")
        source = data.get("source") or "shop"
        value = (data.get("value") or "").strip()
        if source != "shop" and not value:
            raise forms.ValidationError("Укажите значение источника импорта")
        if source == "url" and not shop:
            raise forms.ValidationError("Для импорта по URL выберите магазин")
        if source == "path" and not shop and not value:
            raise forms.ValidationError("Укажите путь к файлу")
        data["source"] = source
        data["value"] = value
        return data


class OrderStatusForm(forms.ModelForm):
    """Форма изменения статуса заказа в админке."""

    class Meta:
        model = Order
        fields = ("status",)
