"""Administración de usuarios en /admin de Django.

Con el registro por defecto, la contraseña se mostraba como texto editable y quedaba sin hash. Esta versión usa el
administrador de usuarios de Django: el alta pide la contraseña dos veces, la valida con AUTH_PASSWORD_VALIDATORS
y la guarda como hash PBKDF2.
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import BaseUserCreationForm

from .models import Usuario


class UsuarioCreationForm(BaseUserCreationForm):
    """Alta de usuario con contraseña validada y con hash."""
    class Meta:
        model = Usuario
        fields = ("nombre", "rol")


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    add_form = UsuarioCreationForm
    list_display = ("nombre", "rol", "is_active", "is_staff")
    ordering = ("nombre",)
    search_fields = ("nombre",)
    fieldsets = (
        (None, {"fields": ("nombre", "password")}),
        ("Rol y permisos", {"fields": ("rol", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("nombre", "rol", "password1", "password2")}),
    )
