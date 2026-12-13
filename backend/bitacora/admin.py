"""Bitácora en el administrador de Django en modo solo lectura."""
from django.contrib import admin

from .models import BitacoraEvento


@admin.register(BitacoraEvento)
class BitacoraAdmin(admin.ModelAdmin):
    """Solo lectura: la bitácora no se edita ni se borra."""
    list_display = ("hora_servidor", "tipo_evento", "estacion", "tecla", "actividad_tarea", "motivo_correccion")
    list_filter = ("tipo_evento", "estacion")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
