"""Rutas de la API REST. Los catálogos usan routers de DRF; los reportes y acciones, vistas propias."""
from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from analisis.views import (AcumulacionView, ComparacionView, IndicadoresView, ConfiguracionView, EstadisticasView, GenerarResumenView,
                            RecomendacionesView, ResumenViewSet, RutaCriticaView)
from bitacora.views import BitacoraViewSet
from cuentas.views import LoginView, LogoutView, YoView
from holding.views import ItemAlmacenadoViewSet, MermaViewSet, ProcesarMermasView
from linea_base.views import BolsasTandasView, ImportarProyeccionView, InsumoViewSet, ProyeccionViewSet
from operacion.views import (AlertasView, MarcasPorRevisarView, BotonViewSet, CorreccionView, EstacionViewSet, PulsacionView, TableroView,
                             TareaEstacionViewSet)
from ordenes.views import OrdenViewSet
from recetas.views import DependenciaViewSet, ItemViewSet, TareaItemViewSet, TareaViewSet, TiempoEsperadoViewSet

router = DefaultRouter()
router.register("estaciones", EstacionViewSet)
router.register("botones", BotonViewSet)
router.register("tareas-estaciones", TareaEstacionViewSet)
router.register("items", ItemViewSet)
router.register("tareas", TareaViewSet)
router.register("tareas-items", TareaItemViewSet)
router.register("dependencias", DependenciaViewSet)
router.register("tiempos-esperados", TiempoEsperadoViewSet)
router.register("ordenes", OrdenViewSet)
router.register("insumos", InsumoViewSet)
router.register("proyecciones", ProyeccionViewSet)
router.register("holding", ItemAlmacenadoViewSet)
router.register("mermas", MermaViewSet)
router.register("bitacora", BitacoraViewSet)
router.register("resumenes", ResumenViewSet)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/login/", LoginView.as_view()),
    path("api/auth/logout/", LogoutView.as_view()),
    path("api/auth/yo/", YoView.as_view()),
    path("api/tablero/", TableroView.as_view()),
    path("api/pulsaciones/", PulsacionView.as_view()),
    path("api/actividades/<int:pk>/corregir/", CorreccionView.as_view()),
    path("api/linea-base/bolsas-tandas/", BolsasTandasView.as_view()),
    path("api/holding-procesar-mermas/", ProcesarMermasView.as_view()),
    path("api/analisis/generar-resumen/", GenerarResumenView.as_view()),
    path("api/alertas/", AlertasView.as_view()),
    path("api/marcas-revisar/", MarcasPorRevisarView.as_view()),
    path("api/configuracion/", ConfiguracionView.as_view()),
    path("api/linea-base/importar/", ImportarProyeccionView.as_view()),
    path("api/reportes/estadisticas/", EstadisticasView.as_view()),
    path("api/reportes/acumulacion/", AcumulacionView.as_view()),
    path("api/reportes/recomendaciones/", RecomendacionesView.as_view()),
    path("api/reportes/comparacion/", ComparacionView.as_view()),
    path("api/reportes/indicadores/", IndicadoresView.as_view()),
    path("api/ordenes/<int:pk>/ruta-critica/", RutaCriticaView.as_view()),
    path("api/", include(router.urls)),
]
