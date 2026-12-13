from django.contrib import admin

from .models import Item, Tarea, TareaItem, DependenciaTareaItem, TiempoEsperado

admin.site.register(Item)
admin.site.register(Tarea)
admin.site.register(TareaItem)
admin.site.register(DependenciaTareaItem)
admin.site.register(TiempoEsperado)
