"""API de reportes de la Vista 2 y el panel (RF-08 a RF-12, RF-15, RF-18). Todos aceptan ?fecha= y ?origen=
(POS o SIMULADA) y delegan los cálculos en AnalizadorProceso. Ningún reporte incluye datos de trabajadores (RNF-06)."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from config import ajustes
from cuentas.models import Rol
from cuentas.permisos import SUPERVISION, roles
from ordenes.models import Orden, OrigenOrden

from . import servicios
from .analizador import AnalizadorProceso
from .models import ResumenEstadistico


class ResumenSerializer(serializers.ModelSerializer):
    """Resumen estadístico guardado por estación y franja."""
    estacion_nombre = serializers.CharField(source="estacion.nombre", read_only=True)

    class Meta:
        model = ResumenEstadistico
        fields = "__all__"


class ResumenViewSet(viewsets.ReadOnlyModelViewSet):
    """Resúmenes guardados (solo lectura)."""
    queryset = ResumenEstadistico.objects.select_related("estacion")
    serializer_class = ResumenSerializer
    permission_classes = [roles(*SUPERVISION)]


def _csv(contenido: str, nombre: str) -> HttpResponse:
    r = HttpResponse(contenido, content_type="text/csv; charset=utf-8")
    r["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return r


class _Reporte(APIView):
    """Base de los reportes: Administrador y Encargado; errores de parámetros como 400."""
    permission_classes = [roles(*SUPERVISION)]

    def handle_exception(self, exc):
        if isinstance(exc, servicios.ParametroInvalido):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def initial(self, request, *args, **kwargs):
        """?origen=POS|SIMULADA limita el reporte (y el resumen que se guarda) a ese origen; sin él se incluyen ambos."""
        super().initial(request, *args, **kwargs)
        self._token_origen = None
        origen = request.query_params.get("origen") or (request.data.get("origen") if request.method == "POST" else None)
        if request.method in ("GET", "POST"):
            self._token_origen = servicios._ORIGEN.set(servicios.validar_origen(origen))

    def finalize_response(self, request, response, *args, **kwargs):
        token = getattr(self, "_token_origen", None)
        if token is not None:
            servicios._ORIGEN.reset(token)
            self._token_origen = None
        return super().finalize_response(request, response, *args, **kwargs)

    def rango(self, request):
        return servicios.rango_de_fecha(request.query_params.get("fecha"))

    def analizador(self, request) -> AnalizadorProceso:
        """El origen ya quedó fijado en initial(); el analizador lo recibe explícito para usarse fuera de la API."""
        return AnalizadorProceso(self.rango(request), servicios._ORIGEN.get())


class GenerarResumenView(_Reporte):
    """POST: guarda el resumen del día por estación y franja (RF-10, RF-12)."""

    def post(self, request):
        resumenes = self.analizador(request).generar_resumen()
        return Response(ResumenSerializer(resumenes, many=True).data)


class EstadisticasView(_Reporte):
    """GET ?medida=&por=&fecha=&formato=csv → n, promedio, mediana, desviación, P90, mínimo y máximo (RF-12)."""

    def get(self, request):
        q = request.query_params
        res = self.analizador(request).estadisticas(q.get("medida", "en_estacion"), q.get("por", "estacion"),
                                                    incluir_tandas=q.get("tandas") == "1")
        if q.get("formato") == "csv":
            return _csv(servicios.estadisticas_csv(res), f"estadisticas_{res['medida']}_por_{res['por']}.csv")
        res["medidas"] = servicios.MEDIDAS
        return Response(res)


class AcumulacionView(_Reporte):
    """GET: largo de la cola de cada estación en franjas de 15 minutos (RF-08)."""

    def get(self, request):
        return Response(self.analizador(request).acumulacion())


class RutaCriticaView(_Reporte):
    """GET: ruta crítica real y esperada de una orden y aporte de cada estación (RF-09)."""

    def get(self, request, pk):
        orden = get_object_or_404(Orden.objects.exclude(origen=OrigenOrden.TANDA), pk=pk)
        return Response(self.analizador(request).ruta_critica(orden))


class RecomendacionesView(_Reporte):
    """GET: utilización por estación y franja y recomendaciones de refuerzo (RF-10)."""

    def get(self, request):
        return Response(self.analizador(request).recomendaciones())


class ComparacionView(_Reporte):
    """GET ?fecha=&formato=csv&seccion=: lo real frente a lo esperado con desviación y semáforo (RF-15, RF-18)."""

    def get(self, request):
        res = self.analizador(request).comparacion(request.query_params.get("fecha"))
        if request.query_params.get("formato") == "csv":
            seccion = request.query_params.get("seccion", "tiempos")
            return _csv(servicios.comparacion_csv(res, seccion), f"comparacion_{seccion}_{res['fecha']}.csv")
        return Response(res)


class IndicadoresView(_Reporte):
    """GET ?fecha=&origen=: indicadores del período (Panel del encargado y Vista 2): órdenes, tiempos promedio frente
    a lo esperado, alertas y merma."""

    def get(self, request):
        return Response(self.analizador(request).indicadores())


class ConfiguracionView(APIView):
    """GET: parámetros vigentes (Administrador y Encargado). PUT: los cambia sin tocar el código (solo Administrador)."""

    def get_permissions(self):
        permitidos = (Rol.ADMINISTRADOR,) if self.request.method == "PUT" else SUPERVISION
        return [roles(*permitidos)()]

    def get(self, request):
        return Response({"valores": ajustes.obtener(), "etiquetas": ajustes.ETIQUETAS})

    def put(self, request):
        try:
            valores = ajustes.guardar(dict(request.data))
        except ajustes.AjusteInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"valores": valores, "etiquetas": ajustes.ETIQUETAS})
