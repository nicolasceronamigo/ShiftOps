"""API de órdenes (RF-01, RF-05, RF-07, RF-09). El POS y el Administrador envían órdenes; Encargado y
Administrador las consultan con sus lotes, estado de entrega y tiempos."""
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.response import Response

from analisis import calculos
from cuentas.models import Rol
from cuentas.permisos import ORDENES, SUPERVISION, roles
from operacion.models import ActividadTarea
from recetas.models import DependenciaTareaItem

from . import servicios
from .fuentes import IntegracionPOS, OrdenesSimuladas
from .models import Orden, OrigenOrden


class LineaSerializer(serializers.Serializer):
    """Línea de una orden entrante con el formato común del POS."""
    item = serializers.IntegerField(min_value=1)
    cantidad = serializers.IntegerField(min_value=1, max_value=100)
    detalle = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    total = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True, default=None)


class NuevaOrdenSerializer(serializers.Serializer):
    """Orden entrante: al menos un producto."""
    items = LineaSerializer(many=True, allow_empty=False)


def orden_json(orden: Orden) -> dict:
    """Orden con sus productos, lotes, estado de entrega (RF-05) y los tres tiempos (RF-07)."""
    acts = list(ActividadTarea.objects.filter(detalle_item_orden__orden=orden)
                .select_related("tarea_item__tarea", "estacion"))
    con_preds = set(DependenciaTareaItem.objects.filter(tarea_item_id__in=[a.tarea_item_id for a in acts])
                    .values_list("tarea_item_id", flat=True))
    marcas = [calculos.MarcaActividad(a.id, a.estacion.nombre, a.hora_inicio_espera, a.hora_inicio, a.hora_fin,
                                      a.tarea_item_id in con_preds) for a in acts]
    t = calculos.tiempos_orden(orden.hora_llegada, marcas)
    return {
        "id": orden.id,
        "hora_llegada": orden.hora_llegada,
        "hora_inicio_cola": orden.hora_inicio_cola,
        "hora_entrega": orden.hora_entrega,
        "origen": orden.origen,
        "lista_para_entrega": orden.esta_lista(),  # RF-05
        "items": [{"item": d.item.nombre, "cantidad": d.cantidad_items} for d in orden.detalles.select_related("item")],
        "lotes": [{"id": a.id, "tarea": a.tarea_item.tarea.nombre, "estacion": a.estacion.nombre,
                   "cantidad": a.cantidad_unidades, "estado": a.estado,
                   "hora_inicio_espera": a.hora_inicio_espera, "hora_inicio": a.hora_inicio,
                   "hora_fin": a.hora_fin} for a in acts],
        "tiempos": t,
    }


class OrdenViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                   viewsets.GenericViewSet):
    # Las tandas planificadas usan una orden interna: no son órdenes de clientes y no se muestran como tales.
    """Órdenes de clientes; las tandas internas (origen TANDA) se excluyen."""
    queryset = Orden.objects.exclude(origen=OrigenOrden.TANDA)

    def get_permissions(self):
        if self.action == "create":
            return [roles(*ORDENES)()]
        return [roles(*SUPERVISION)()]

    def list(self, request):
        """Sin parámetros: las 50 órdenes más recientes. Con ?fecha=AAAA-MM-DD: todas las de ese día (hasta 500).
        ?origen=POS|SIMULADA filtra por origen (RF-09: la Vista 2 elige la orden de la fecha consultada)."""
        from analisis.servicios import ParametroInvalido, rango_de_fecha, validar_origen
        qs = self.get_queryset()
        try:
            rango = rango_de_fecha(request.query_params.get("fecha"))
            origen = validar_origen(request.query_params.get("origen"))
        except ParametroInvalido as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if origen:
            qs = qs.filter(origen=origen)
        if rango:
            ordenes = qs.filter(hora_llegada__gte=rango[0], hora_llegada__lt=rango[1])[:500]
        else:
            ordenes = qs[:50]
        return Response([orden_json(o) for o in ordenes])

    def retrieve(self, request, pk=None):
        return Response(orden_json(self.get_object()))

    def create(self, request):
        s = NuevaOrdenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        pedido = [dict(l) for l in s.validated_data["items"]]
        try:
            if request.user.rol == Rol.POS:   # orden real enviada por el POS del local
                fuente = IntegracionPOS([pedido])
            else:                             # el administrador envía órdenes de prueba con el formato del POS
                fuente = OrdenesSimuladas(pedidos=[pedido])
            orden = fuente.procesar()[0]
        except servicios.ErrorOrden as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(orden_json(orden), status=status.HTTP_201_CREATED)
