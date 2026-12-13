from django.contrib import admin

from .models import Orden, DetalleItemOrden

admin.site.register(Orden)
admin.site.register(DetalleItemOrden)
