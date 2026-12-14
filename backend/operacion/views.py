"""API de operación: tablero de las pantallas de estación, pulsaciones del botón, estaciones y botones
(RF-01, RNF-09), dotación, alertas, correcciones y marcas por revisar (RF-06)."""
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.validators import UniqueValidator
from rest_framework.views import APIView

from cuentas.permisos import (CAPTURA, SUPERVISION, LecturaTodosEscrituraAdmin, LecturaTodosEscrituraSupervision,
                              roles)
from holding.servicios import procesar_mermas_si_corresponde
from linea_base import servicios as linea_base

from . import servicios
from .dispositivos import dispositivo_para
from .models import ActividadTarea, Boton, Estacion, TareaEstacion


# ---------------------------------------------------------------- catálogos
TECLAS_VALIDAS = ("1", "2", "3", "4", "5", "6")  # cada receptor admite hasta 6 botones (RNF-09)


class EstacionSerializer(serializers.ModelSerializer):
    """Estación con sus teclas y lotes pendientes. No permite desactivar una estación con lotes sin
    terminar, y un cambio de capacidad se registra como cambio de dotación en la bitácora.
    """
    capacidad_personal = serializers.IntegerField(min_value=1, max_value=50, required=False)
    umbral_alerta_tiempo = serializers.IntegerField(min_value=1, max_value=36000, required=False)
    teclas = serializers.SerializerMethodField()
    lotes_pendientes = serializers.SerializerMethodField()

    class Meta:
        model = Estacion
        fields = "__all__"

    def get_teclas(self, obj):
        return [b.tecla_asignada for b in obj.botones.all()]

    def get_lotes_pendientes(self, obj):
        return ActividadTarea.objects.filter(estacion=obj, hora_fin__isnull=True).count()

    def validate(self, data):
        # Una estación inactiva deja de recibir lotes y pulsaciones: antes no debe tener lotes sin terminar.
        if self.instance and self.instance.activo and data.get("activo") is False:
            n = ActividadTarea.objects.filter(estacion=self.instance, hora_fin__isnull=True).count()
            if n:
                raise serializers.ValidationError(
                    f"La estación tiene {n} lote(s) sin terminar: termínelos o corríjalos antes de desactivarla")
        return data

    def update(self, instance, validated_data):
        capacidad = validated_data.pop("capacidad_personal", None)
        instance = super().update(instance, validated_data)
        if capacidad is not None:  # el cambio de dotación queda en la bitácora (RF-10)
            instance = servicios.registrar_dotacion(instance, capacidad, self.context["request"].user)
        return instance


class BotonSerializer(serializers.ModelSerializer):
    """Tecla 1 a 6 asignada a una estación; no se permite repetir una tecla."""
    tecla_asignada = serializers.CharField(
        max_length=10, validators=[UniqueValidator(queryset=Boton.objects.all(),
                                                   message="La tecla ya está asignada a otra estación")])

    class Meta:
        model = Boton
        fields = "__all__"

    def validate_tecla_asignada(self, valor):
        valor = valor.strip()
        if valor not in TECLAS_VALIDAS:
            raise serializers.ValidationError("La tecla debe ser una de: " + ", ".join(TECLAS_VALIDAS))
        return valor


class TareaEstacionSerializer(serializers.ModelSerializer):
    """Estación donde se realiza una tarea. Si una tarea tiene varias, los lotes van a la primera
    asignada (estación principal); las demás quedan como alternativas registradas.
    """
    class Meta:
        model = TareaEstacion
        fields = "__all__"


class EstacionViewSet(viewsets.ModelViewSet):
    """Estaciones; escritura del Administrador y acción `dotacion` para el Encargado."""
    queryset = Estacion.objects.prefetch_related("botones")
    serializer_class = EstacionSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]

    @action(detail=True, methods=["post"], permission_classes=[roles(*SUPERVISION)])
    def dotacion(self, request, pk=None):
        """POST {capacidad_personal}: el encargado registra la dotación de la estación, sin identificar personas."""
        estacion = self.get_object()
        try:
            cap = int(request.data.get("capacidad_personal"))
            estacion = servicios.registrar_dotacion(estacion, cap, request.user)
        except (TypeError, ValueError) as e:
            detalle = str(e) if isinstance(e, servicios.ErrorCorreccion) else "La dotación debe ser un número entero"
            return Response({"detail": detalle}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EstacionSerializer(estacion).data)


class BotonViewSet(viewsets.ModelViewSet):
    """Asignación de teclas a estaciones (Administrador)."""
    queryset = Boton.objects.select_related("estacion")
    serializer_class = BotonSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]


class TareaEstacionViewSet(viewsets.ModelViewSet):
    """Asignación de tareas a estaciones (Encargado y Administrador, para editar recetas)."""
    queryset = TareaEstacion.objects.all()
    serializer_class = TareaEstacionSerializer
    permission_classes = [LecturaTodosEscrituraSupervision]


# ---------------------------------------------------------------- tablero y captura
def lote_json(a: ActividadTarea, ahora) -> dict:
    """Representación de un lote para la pantalla de estación, con su semáforo."""
    sem = servicios.estado_semaforo(a, ahora)
    espera = (ahora - a.hora_inicio_espera).total_seconds() if a.hora_inicio_espera and not a.hora_inicio else None
    return {
        "id": a.id,
        "tarea": a.tarea_item.tarea.nombre,
        "item": a.tarea_item.item.nombre,
        "cantidad": a.cantidad_unidades,
        "orden": a.detalle_item_orden.orden_id,
        "estado": a.estado,
        "hora_inicio_espera": a.hora_inicio_espera,
        "hora_inicio": a.hora_inicio,
        "espera": espera,
        "transcurrido": sem["transcurrido"],
        "esperado": sem["esperado"],
        "semaforo": sem["color"],
    }


class TableroView(APIView):
    """Estado de todas las estaciones: lote en curso, cola y lotes bloqueados (RF-03, RF-11)."""
    permission_classes = [roles(*CAPTURA)]

    def get(self, request):
        ahora = timezone.now()
        procesar_mermas_si_corresponde(ahora)  # lo vencido en el holding pasa a merma sin intervención
        tandas = linea_base.tandas_planificadas(ahora)
        data = []
        for e in Estacion.objects.filter(activo=True).prefetch_related("botones"):
            actual = servicios.en_curso(e)
            cola = [lote_json(a, ahora) for a in servicios.cola(e)]
            tandas_e = [t for t in tandas if t["estacion"] == e.id and t["pendientes"] > 0]
            for lote in cola:
                lote["alerta_cola"] = lote["espera"] is not None and lote["espera"] > e.umbral_alerta_tiempo
            data.append({
                "id": e.id,
                "nombre": e.nombre,
                "teclas": [b.tecla_asignada for b in e.botones.all()],
                "capacidad_personal": e.capacidad_personal,
                "umbral_alerta_tiempo": e.umbral_alerta_tiempo,
                "en_curso": lote_json(actual, ahora) if actual else None,
                "proxima_accion": "TERMINAR" if actual else ("INICIAR" if cola or tandas_e else "SIN TAREA"),
                "cola": cola,
                "tandas": tandas_e,
                "bloqueados": [lote_json(a, ahora) for a in servicios.bloqueados(e)[:10]],
            })
        return Response({"hora_servidor": ahora, "estaciones": data, "holding": servicios.holding_vigente(ahora)})


class AlertasView(APIView):
    """Alertas del turno para el encargado: lotes en rojo y esperas sobre el umbral de la estación (RF-11)."""
    permission_classes = [roles(*SUPERVISION)]

    def get(self, request):
        ahora = timezone.now()
        return Response({"hora_servidor": ahora, "alertas": servicios.alertas(ahora)})


class MarcasPorRevisarView(APIView):
    """GET: marcas sospechosas del día (lote abierto demasiado tiempo o pulsación doble) para corregir (RF-06)."""
    permission_classes = [roles(*SUPERVISION)]

    def get(self, request):
        return Response({"marcas": servicios.marcas_por_revisar()})


class PulsacionView(APIView):
    """POST {tecla}: inicia o termina el lote según el estado de la estación (RF-04)."""
    permission_classes = [roles(*CAPTURA)]

    def post(self, request):
        tecla = str(request.data.get("tecla", "")).strip()[:10]
        if not tecla:
            return Response({"detail": "Falta la tecla"}, status=status.HTTP_400_BAD_REQUEST)
        dispositivo = dispositivo_para(tecla)
        respuesta = dispositivo.procesar_pulsacion()
        respuesta["dispositivo"] = type(dispositivo).__name__
        return Response(respuesta)


class CorreccionView(APIView):
    """POST {campo, nueva_hora, motivo}: corrección de una marca por el encargado (RF-06)."""
    permission_classes = [roles(*SUPERVISION)]

    def post(self, request, pk):
        valor = request.data.get("nueva_hora")
        nueva = parse_datetime(valor) if valor else None
        if valor and nueva is None:
            return Response({"detail": "nueva_hora debe tener formato ISO 8601"}, status=status.HTTP_400_BAD_REQUEST)
        if nueva is not None and timezone.is_naive(nueva):
            nueva = timezone.make_aware(nueva)
        try:
            act = servicios.corregir_marca(pk, request.data.get("campo", ""), nueva,
                                           request.data.get("motivo", ""), request.user)
        except servicios.ErrorCorreccion as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except ActividadTarea.DoesNotExist:
            return Response({"detail": "Actividad no encontrada"}, status=status.HTTP_404_NOT_FOUND)
        return Response(lote_json(act, timezone.now()))
