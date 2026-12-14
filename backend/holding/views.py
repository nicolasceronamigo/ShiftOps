"""API del holding: producto almacenado vigente (con su hora límite) y mermas registradas."""
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from cuentas.permisos import SUPERVISION, roles

from .models import ItemAlmacenado, Merma
from .servicios import procesar_mermas


class ItemAlmacenadoSerializer(serializers.ModelSerializer):
    """Producto almacenado con los segundos que le quedan antes de vencer."""
    item_nombre = serializers.CharField(source="item.nombre", read_only=True)
    segundos_restantes = serializers.SerializerMethodField()

    class Meta:
        model = ItemAlmacenado
        fields = "__all__"

    def get_segundos_restantes(self, obj):
        return max(0.0, (obj.hora_merma - timezone.now()).total_seconds())

    def validate(self, data):
        inicio = data.get("hora_almacenado") or (self.instance.hora_almacenado if self.instance else None)
        limite = data.get("hora_merma") or (self.instance.hora_merma if self.instance else None)
        if inicio and limite and limite <= inicio:
            raise serializers.ValidationError("Hora_Merma debe ser posterior a Hora_Almacenado")
        return data


class MermaSerializer(serializers.ModelSerializer):
    """Merma registrada, con el nombre del producto."""
    item_nombre = serializers.CharField(source="item.nombre", read_only=True)

    class Meta:
        model = Merma
        fields = "__all__"


class ItemAlmacenadoViewSet(viewsets.ModelViewSet):
    """Holding. ?vigente=1 muestra solo lo almacenado que aún no vence."""
    queryset = ItemAlmacenado.objects.select_related("item")
    serializer_class = ItemAlmacenadoSerializer
    permission_classes = [roles(*SUPERVISION)]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("vigente") == "1":
            qs = qs.filter(cantidad_disponible__gt=0, hora_merma__gt=timezone.now())
        return qs


class MermaViewSet(viewsets.ReadOnlyModelViewSet):
    """Mermas (solo lectura), de la más reciente a la más antigua."""
    queryset = Merma.objects.select_related("item").order_by("-hora_registro", "-id")
    serializer_class = MermaSerializer
    permission_classes = [roles(*SUPERVISION)]


class ProcesarMermasView(APIView):
    """Pasa a merma lo vencido del holding (también ocurre solo al consultar el tablero)."""
    permission_classes = [roles(*SUPERVISION)]

    def post(self, request):
        return Response({"unidades_en_merma": procesar_mermas()})
