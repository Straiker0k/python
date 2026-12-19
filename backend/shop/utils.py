"""Вспомогательные функции: токены подтверждения email и ссылки."""
from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator


class _BaseTokenGenerator(PasswordResetTokenGenerator):
    key_suffix = ""

    def _make_hash_value(self, user, timestamp):
        return (
            f"{user.pk}{timestamp}{self.key_suffix}"
        )


class EmailConfirmationTokenGenerator(_BaseTokenGenerator):
    """Токен подтверждения email. Становится недействительным после активации."""

    key_suffix = "email-confirmation"

    def _make_hash_value(self, user, timestamp):
        return f"{user.pk}{user.email}{user.is_active}{timestamp}{self.key_suffix}"


class PasswordResetTokenGeneratorCustom(_BaseTokenGenerator):
    """Токен сброса пароля. Недействителен после смены пароля."""

    key_suffix = "password-reset"

    def _make_hash_value(self, user, timestamp):
        return f"{user.pk}{user.password}{user.last_login}{timestamp}{self.key_suffix}"


email_confirmation_token = EmailConfirmationTokenGenerator()
password_reset_token = PasswordResetTokenGeneratorCustom()


def build_confirmation_link(user) -> str:
    token = email_confirmation_token.make_token(user)
    return f"{settings.SITE_URL}/api/v1/register/confirm/?token={token}"


def build_password_reset_link(user) -> str:
    token = password_reset_token.make_token(user)
    return f"{settings.SITE_URL}/api/v1/password-reset/confirm/?token={token}"
