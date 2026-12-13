"""API de la línea base (Vista 1): insumos, proyección por franja, inventario entregado (RF-18),
bolsas y tandas con tiempo por porción (RF-17) e importación CSV/Excel (RF-16)."""
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from analisis import calculos
from config import ajustes
from cuentas.permisos import SUPERVISION, LecturaTodosEscrituraAdmin, roles
from cuentas.models import Rol

from . import servicios
from .tandas import Tanda
from .models import Insumo, LineaBaseProyeccion


class InsumoSerializer(serializers.ModelSerializer):
    """Insumo; el código es único y las reglas de tanda deben ser positivas."""
    tarea_item_nombre = serializers.CharField(source="tarea_item", read_only=True, default=None)
    codigo = serializers.RegexField(r"^[A-Za-z0-9_-]{1,20}$", error_messages={
        "invalid": "El código solo admite letras, números, guion y guion bajo (máximo 20)"})
    unidades_por_bolsa = serializers.IntegerField(min_value=1, max_value=100000)
    bolsas_por_parada = serializers.IntegerField(min_value=1, max_value=1000)
    caducidad_minutos = serializers.IntegerField(min_value=1, max_value=100000)

    class Meta:
        model = Insumo
        fields = "__all__"

    def validate_codigo(self, valor):
        qs = Insumo.objects.filter(codigo=valor)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Ya existe un insumo con ese código")
        return valor


class ProyeccionSerializer(serializers.ModelSerializer):
    """Proyección de un insumo en una franja HH:00-HH:59."""
    insumo_codigo = serializers.CharField(source="insumo.codigo", read_only=True)

    class Meta:
        model = LineaBaseProyeccion
        fields = "__all__"

    def validate_franja_horaria(self, valor):
        if not servicios.franja_valida(valor):
            raise serializers.ValidationError("La franja debe tener el formato HH:00-HH:59 (por ejemplo, 12:00-12:59)")
        return valor


class InsumoViewSet(viewsets.ModelViewSet):
    """Insumos (escritura del Administrador)."""
    queryset = Insumo.objects.select_related("tarea_item__item", "tarea_item__tarea")
    serializer_class = InsumoSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]


class ProyeccionViewSet(viewsets.ModelViewSet):
    """Proyección por franja, con la acción `inventario` para registrar las bolsas entregadas."""
    queryset = LineaBaseProyeccion.objects.select_related("insumo")
    serializer_class = ProyeccionSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]

    @action(detail=True, methods=["post"], permission_classes=[roles(*SUPERVISION)])
    def inventario(self, request, pk=None):
        """POST {inventario_entregado}: el encargado o el administrador registran las bolsas entregadas al turno."""
        proy = self.get_object()
        try:
            valor = int(request.data.get("inventario_entregado"))
        except (TypeError, ValueError):
            valor = -1
        if not 0 <= valor <= 100000:
            return Response({"detail": "El inventario entregado debe ser un número entero de 0 a 100000"},
                            status=status.HTTP_400_BAD_REQUEST)
        proy.inventario_entregado = valor
        proy.save(update_fields=["inventario_entregado"])
        return Response(ProyeccionSerializer(proy).data)


def _por_porcion_esperado(p: LineaBaseProyeccion) -> dict:
    """Tiempo esperado de la tanda en la franja de la proyección y su tiempo por porción (RF-17)."""
    hora = timezone.localtime().replace(hour=int(p.franja_horaria[:2]), minute=0, second=0, microsecond=0)
    t = Tanda(p.insumo.codigo, p.franja_horaria, servicios.porciones_por_tanda(p.insumo), hora,
              servicios.duracion_esperada_tanda(p.insumo, hora))
    return {"duracion_tanda_esperada": t.duracion_segundos, "segundos_por_porcion_esperado": t.tiempo_por_porcion()}


class BolsasTandasView(APIView):
    """GET ?incremento=0.10 → bolsas y tandas planificadas por insumo y franja (RF-17).

    Sin el parámetro usa el incremento configurado.
    """
    permission_classes = [roles(*SUPERVISION)]

    def get(self, request):
        crudo = request.query_params.get("incremento")
        try:
            incremento = float(crudo) if crudo is not None else ajustes.obtener_uno("incremento")
        except ValueError:
            return Response({"detail": "incremento debe ser un número (0,10 equivale a 10 %)"},
                            status=status.HTTP_400_BAD_REQUEST)
        if not 0 <= incremento <= 5:
            return Response({"detail": "incremento debe estar entre 0 y 5"}, status=status.HTTP_400_BAD_REQUEST)
        filas = []
        for p in LineaBaseProyeccion.objects.select_related("insumo").order_by("insumo__codigo", "franja_horaria"):
            r = p.calcular_bolsas_y_tandas(incremento)
            filas.append({"proyeccion": p.id, "insumo": p.insumo.codigo, "nombre": p.insumo.nombre,
                          "franja": p.franja_horaria, "unidades_proyectadas": p.insumo_proyectado, **r,
                          "porciones_por_tanda": servicios.porciones_por_tanda(p.insumo),
                          **_por_porcion_esperado(p),
                          "inventario_entregado": p.inventario_entregado,
                          "saldo_estimado": calculos.saldo_inventario(p.inventario_entregado, r["bolsas"])})
        return Response({"incremento": incremento, "filas": filas})


class ImportarProyeccionView(APIView):
    """POST multipart con «archivo» (.csv o .xlsx): importa la proyección horaria por insumo (RF-16)."""
    permission_classes = [roles(Rol.ADMINISTRADOR)]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        archivo = request.FILES.get("archivo")
        if archivo is None:
            return Response({"detail": "Adjunte un archivo CSV o Excel en el campo «archivo»"},
                            status=status.HTTP_400_BAD_REQUEST)
        if archivo.size > servicios.MAX_BYTES:
            return Response({"detail": "El archivo supera el máximo de 2 MB"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            resultado = servicios.importar_proyeccion(archivo.name, archivo.read())
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(resultado)
