from rest_framework.permissions import BasePermission


class IsActiveUser(BasePermission):
    """Доступ только подтверждённым (активным) пользователям."""

    message = "Необходимо подтвердить email и войти в систему."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_active)
