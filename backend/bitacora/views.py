"""Consulta de la bitácora (solo lectura) para el encargado, filtrable por tipo de evento."""
from rest_framework import pagination, serializers, viewsets

from cuentas.permisos import SUPERVISION, roles

from .models import BitacoraEvento


class EventoSerializer(serializers.ModelSerializer):
    """Evento de la bitácora con el nombre de la estación y del usuario (si es una corrección)."""
    estacion_nombre = serializers.CharField(source="estacion.nombre", default=None, read_only=True)
    usuario_nombre = serializers.CharField(source="usuario.nombre", default=None, read_only=True)

    class Meta:
        model = BitacoraEvento
        fields = "__all__"


class BitacoraViewSet(viewsets.ReadOnlyModelViewSet):
    """Solo lectura: la bitácora no se modifica ni se borra desde la API."""
    queryset = BitacoraEvento.objects.select_related("estacion", "usuario")
    pagination_class = pagination.LimitOffsetPagination
    serializer_class = EventoSerializer
    permission_classes = [roles(*SUPERVISION)]

    def get_queryset(self):
        """?tipo=CORRECCION,DOTACION filtra por tipo de evento (panel del encargado)."""
        qs = super().get_queryset()
        tipos = [t for t in self.request.query_params.get("tipo", "").upper().split(",") if t]
        return qs.filter(tipo_evento__in=tipos) if tipos else qs
