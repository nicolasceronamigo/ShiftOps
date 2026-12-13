from django.contrib import admin

from .models import Estacion, Boton, TareaEstacion, ActividadTarea

admin.site.register(Estacion)
admin.site.register(Boton)
admin.site.register(TareaEstacion)
admin.site.register(ActividadTarea)
