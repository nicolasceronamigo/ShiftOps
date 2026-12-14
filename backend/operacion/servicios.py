"""Colas y captura de pulsaciones (RF-03 a RF-06).

Reglas:
- Cada estación procesa un solo lote a la vez.
- El botón actúa según el estado: si no hay lote en curso, inicia el primero de la cola;
  si hay uno en curso, lo termina y libera los lotes que dependían de él.
- Todo ocurre en una sola transacción junto con el evento de la bitácora.
"""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import transaction

from django.utils import timezone

from analisis import calculos
from bitacora.models import BitacoraEvento, TipoEvento
from config import ajustes
from holding.models import ItemAlmacenado
from holding.servicios import almacenar_tanda
from linea_base import servicios as linea_base
from ordenes.models import OrigenOrden
from recetas.models import DependenciaTareaItem, Franja, TareaItem, TiempoEsperado

from .models import ActividadTarea, Boton, Estacion, TareaEstacion


# ---------------------------------------------------------------- consultas
def _base(estacion):
    """Consulta base de lotes de una estación con sus relaciones, para evitar consultas por fila."""
    return (ActividadTarea.objects.filter(estacion=estacion)
            .select_related("tarea_item__tarea", "tarea_item__item", "detalle_item_orden__orden"))


def en_curso(estacion):
    """Lote que la estación está procesando. Hay a lo más uno: el botón no inicia otro hasta terminarlo."""
    return _base(estacion).filter(hora_inicio__isnull=False, hora_fin__isnull=True).first()


def cola(estacion):
    """Lotes disponibles, ordenados por la hora en que quedaron disponibles y luego por llegada de la orden."""
    return (_base(estacion).filter(hora_inicio_espera__isnull=False, hora_inicio__isnull=True)
            .order_by("hora_inicio_espera", "detalle_item_orden__orden__hora_llegada", "id"))


def bloqueados(estacion):
    """Lotes que todavía esperan a sus predecesoras (se muestran en gris)."""
    return (_base(estacion).filter(hora_inicio_espera__isnull=True, hora_inicio__isnull=True)
            .order_by("detalle_item_orden__orden__hora_llegada", "id"))


def franja_de(hora) -> str:
    """PUNTA o VALLE según la hora local y las franjas punta configuradas."""
    local = timezone.localtime(hora)
    for desde, hasta in settings.SHIFTOPS["FRANJAS_PUNTA"]:
        if desde <= local.hour < hasta:
            return Franja.PUNTA
    return Franja.VALLE


def tiempo_esperado(actividad: ActividadTarea, hora) -> int | None:
    """Tiempo esperado del lote según la franja en que comenzó (RF-14)."""
    te = TiempoEsperado.objects.filter(tarea_item=actividad.tarea_item, franja_horaria=franja_de(hora)).first()
    return te.duracion_esperada if te else None


def estado_semaforo(actividad: ActividadTarea, ahora=None) -> dict:
    """Semáforo del lote (RF-11): compara el tiempo transcurrido con el esperado usando los rangos
    configurables. Un lote sin iniciar queda en gris.
    """
    ahora = ahora or timezone.now()
    if not actividad.hora_inicio:
        return {"transcurrido": None, "esperado": None, "color": calculos.GRIS}
    fin = actividad.hora_fin or ahora
    transcurrido = (fin - actividad.hora_inicio).total_seconds()
    esperado = tiempo_esperado(actividad, actividad.hora_inicio)
    # Los rangos se leen en cada uso: un cambio de configuración se aplica sin tocar el código (RF-11).
    cfg = ajustes.obtener()
    color = calculos.semaforo(transcurrido, esperado, cfg["semaforo_verde"], cfg["semaforo_amarillo"])
    return {"transcurrido": transcurrido, "esperado": esperado, "color": color}


# ---------------------------------------------------------------- reglas
def _lotes_por_paso(detalle) -> dict:
    """Lotes de un ítem de la orden agrupados por paso de receta (un paso puede tener varios lotes)."""
    lotes: dict[int, list[ActividadTarea]] = {}
    for a in ActividadTarea.objects.filter(detalle_item_orden=detalle):
        lotes.setdefault(a.tarea_item_id, []).append(a)
    return lotes


def _predecesoras(tarea_item_id: int) -> list[int]:
    """Pasos de los que depende un paso de receta."""
    return list(DependenciaTareaItem.objects.filter(tarea_item_id=tarea_item_id)
                .values_list("tarea_predecesora_id", flat=True))


def _liberar_dependientes(terminada: ActividadTarea, hora):
    """Deja disponibles los lotes de la misma orden cuyas predecesoras ya terminaron todos sus lotes.

    Un paso de la receta puede tener varios lotes (cuando la cantidad supera el tamaño máximo de lote);
    el paso siguiente se libera cuando terminan todos. Una predecesora sin lotes en la orden (por ejemplo,
    un ítem tomado del holding) no bloquea.
    """
    lotes = _lotes_por_paso(terminada.detalle_item_orden)
    candidatos = (DependenciaTareaItem.objects.filter(tarea_predecesora=terminada.tarea_item)
                  .values_list("tarea_item_id", flat=True).distinct())
    for paso_id in candidatos:
        pendientes = [l for l in lotes.get(paso_id, []) if l.hora_inicio_espera is None]
        if not pendientes:
            continue
        if all(l.hora_fin is not None for p in _predecesoras(paso_id) for l in lotes.get(p, [])):
            for lote in pendientes:
                lote.hora_inicio_espera = hora
                lote.save(update_fields=["hora_inicio_espera"])


def _rebloquear_dependientes(reabierta: ActividadTarea):
    """Al reabrir un lote, los lotes siguientes que aún no comienzan vuelven a esperar a sus predecesoras."""
    lotes = _lotes_por_paso(reabierta.detalle_item_orden)
    for paso_id in (DependenciaTareaItem.objects.filter(tarea_predecesora=reabierta.tarea_item)
                    .values_list("tarea_item_id", flat=True).distinct()):
        for lote in lotes.get(paso_id, []):
            if lote.hora_inicio is None and lote.hora_inicio_espera is not None:
                lote.hora_inicio_espera = None
                lote.save(update_fields=["hora_inicio_espera"])


def _actualizar_marcas_de_orden(orden):
    """Recalcula la hora de inicio de la primera tarea y la hora de entrega a partir de los lotes."""
    lotes = list(ActividadTarea.objects.filter(detalle_item_orden__orden=orden))
    inicios = [l.hora_inicio for l in lotes if l.hora_inicio]
    completa = bool(lotes) and all(l.hora_fin for l in lotes)
    inicio = min(inicios) if inicios else None
    entrega = max(l.hora_fin for l in lotes) if completa else None
    if orden.hora_inicio_cola != inicio or orden.hora_entrega != entrega:
        orden.hora_inicio_cola, orden.hora_entrega = inicio, entrega
        orden.save(update_fields=["hora_inicio_cola", "hora_entrega"])


def _evento(tipo, hora, tecla="", estacion=None, actividad=None, motivo="", usuario=None):
    """Agrega un evento a la bitácora (solo inserción). `usuario` se registra en correcciones y cambios de
    dotación; queda vacío en las pulsaciones, que no identifican a quien presiona (RNF-06).
    """
    return BitacoraEvento.objects.create(tipo_evento=tipo, hora_servidor=hora, tecla=tecla, estacion=estacion,
                                         actividad_tarea=actividad, motivo_correccion=motivo, usuario=usuario)


@transaction.atomic
def procesar_pulsacion(tecla: str, hora=None) -> dict:
    """Procesa la pulsación de un botón (RF-04). La hora la asigna siempre el servidor (RNF-07).

    Regla de dos pulsaciones: si la estación tiene un lote en curso, la pulsación lo termina, libera las tareas
    siguientes de la orden y, si era una tanda, almacena sus porciones en el holding. Si no hay lote en curso, inicia
    el primero de la cola; con la cola vacía inicia la siguiente tanda planificada de la estación, y si tampoco hay,
    registra «sin tarea» sin cambiar ningún lote. Todo se registra en la bitácora en la misma transacción.
    """
    hora = hora or timezone.now()
    boton = Boton.objects.filter(tecla_asignada=tecla, estacion__activo=True).first()
    if boton is None:
        _evento(TipoEvento.TECLA_DESCONOCIDA, hora, tecla)
        return {"accion": "TECLA_DESCONOCIDA", "tecla": tecla}

    # Bloquea la fila de la estación: dos pulsaciones simultáneas se procesan una tras otra.
    estacion = Estacion.objects.select_for_update().get(pk=boton.estacion_id)

    actual = en_curso(estacion)
    if actual is not None:
        actual.hora_fin = hora
        actual.save(update_fields=["hora_fin"])
        orden = actual.detalle_item_orden.orden
        _liberar_dependientes(actual, hora)
        _actualizar_marcas_de_orden(orden)
        if orden.origen == OrigenOrden.TANDA:
            almacenar_tanda(actual, hora)  # las porciones de la tanda quedan en el holding con su hora límite
        _evento(TipoEvento.TERMINO, hora, tecla, estacion, actual)
        return {"accion": "TERMINO", "estacion": estacion.nombre, "actividad": actual.id,
                "tanda": orden.origen == OrigenOrden.TANDA}

    siguiente = cola(estacion).first()
    if siguiente is not None:
        siguiente.hora_inicio = hora
        siguiente.save(update_fields=["hora_inicio"])
        _actualizar_marcas_de_orden(siguiente.detalle_item_orden.orden)
        _evento(TipoEvento.INICIO, hora, tecla, estacion, siguiente)
        return {"accion": "INICIO", "estacion": estacion.nombre, "actividad": siguiente.id, "tanda": False}

    # Sin lotes de órdenes en la cola: si la estación tiene tandas planificadas pendientes en esta franja, inicia una.
    tandas = linea_base.tandas_pendientes_de_estacion(estacion, hora)
    if tandas:
        tanda = linea_base.iniciar_tanda(tandas[0]["insumo"], hora)
        _evento(TipoEvento.INICIO, hora, tecla, estacion, tanda)
        return {"accion": "INICIO", "estacion": estacion.nombre, "actividad": tanda.id, "tanda": True}

    _evento(TipoEvento.SIN_TAREA, hora, tecla, estacion)
    return {"accion": "SIN_TAREA", "estacion": estacion.nombre}


class ErrorCorreccion(ValueError):
    """Corrección rechazada por una regla de RF-06; el mensaje se muestra tal cual al encargado."""
    pass


@transaction.atomic
def corregir_marca(actividad_id: int, campo: str, nueva_hora, motivo: str, usuario=None, hora=None) -> ActividadTarea:
    """Corrección de una marca por el encargado (RF-06).

    Permite iniciar o terminar manualmente un lote cuyo botón no se presionó, reabrir un lote terminado por error
    (nueva hora vacía en hora_fin) o anular un inicio duplicado (nueva hora vacía en hora_inicio). El motivo es
    obligatorio. La marca original no se borra: queda en el evento de la bitácora, con el usuario y el motivo.
    """
    hora = hora or timezone.now()
    if campo not in ("hora_inicio", "hora_fin"):
        raise ErrorCorreccion("Solo se puede corregir hora_inicio u hora_fin")
    if not motivo or not motivo.strip():
        raise ErrorCorreccion("El motivo es obligatorio")
    act = ActividadTarea.objects.select_for_update().select_related(
        "detalle_item_orden__orden", "estacion").get(pk=actividad_id)
    original = getattr(act, campo)
    if nueva_hora is not None and nueva_hora > hora + timedelta(seconds=5):
        raise ErrorCorreccion("La nueva hora no puede ser futura")

    if campo == "hora_fin":
        if nueva_hora is not None:
            if act.hora_inicio is None:
                raise ErrorCorreccion("El lote no tiene hora de inicio: corrija primero el inicio")
            if nueva_hora < act.hora_inicio:
                raise ErrorCorreccion("La hora de término no puede ser anterior al inicio")
        else:  # reabrir
            siguientes = ActividadTarea.objects.filter(
                detalle_item_orden=act.detalle_item_orden, hora_inicio__isnull=False,
                tarea_item__dependencias__tarea_predecesora=act.tarea_item)
            if siguientes.exists():
                raise ErrorCorreccion("No se puede reabrir: la tarea siguiente de esta orden ya comenzó")
            otro = en_curso(act.estacion)
            if otro is not None and otro.pk != act.pk:
                raise ErrorCorreccion("La estación ya tiene un lote en curso")
    else:
        if nueva_hora is not None:
            if act.hora_fin and nueva_hora > act.hora_fin:
                raise ErrorCorreccion("La hora de inicio no puede ser posterior al término")
            if act.hora_inicio_espera is None:
                raise ErrorCorreccion("El lote aún espera a sus predecesoras: no puede iniciarse")
            if nueva_hora < act.hora_inicio_espera:
                raise ErrorCorreccion("El inicio no puede ser anterior a la hora en que el lote quedó disponible")
            if act.hora_inicio is None and act.hora_fin is None:
                otro = en_curso(act.estacion)
                if otro is not None and otro.pk != act.pk:
                    raise ErrorCorreccion("La estación ya tiene un lote en curso")
        elif act.hora_fin is not None:
            raise ErrorCorreccion("Para anular el inicio, el lote no debe tener hora de término")

    setattr(act, campo, nueva_hora)
    act.save(update_fields=[campo])
    orden = act.detalle_item_orden.orden
    if campo == "hora_fin":
        if nueva_hora is not None:
            _liberar_dependientes(act, nueva_hora)
        else:
            _rebloquear_dependientes(act)
    _actualizar_marcas_de_orden(orden)

    def fmt(v):
        return timezone.localtime(v).strftime("%H:%M:%S") if v else "vacía"
    quien = f" · por {usuario.nombre}" if usuario is not None else ""
    texto = f"{motivo.strip()} [{campo}: {fmt(original)} → {fmt(nueva_hora)}{quien}]"
    _evento(TipoEvento.CORRECCION, hora, "", act.estacion, act, texto[:255], usuario)
    return act


# ---------------------------------------------------------------- dotación, alertas y holding en pantalla
@transaction.atomic
def registrar_dotacion(estacion: Estacion, capacidad: int, usuario=None, hora=None) -> Estacion:
    """Registra la dotación (cantidad de personas, sin identificarlas) de una estación (RF-10).

    Cada cambio queda en la bitácora para comparar el tiempo en estación antes y después del refuerzo.
    """
    hora = hora or timezone.now()
    if capacidad < 1 or capacidad > 50:
        raise ErrorCorreccion("La dotación debe estar entre 1 y 50 personas")
    estacion = Estacion.objects.select_for_update().get(pk=estacion.pk)
    anterior = estacion.capacidad_personal
    if anterior == capacidad:
        return estacion
    estacion.capacidad_personal = capacidad
    estacion.save(update_fields=["capacidad_personal"])
    _evento(TipoEvento.DOTACION, hora, "", estacion, None, f"Dotación de {estacion.nombre}: {anterior} → {capacidad}",
            usuario)
    return estacion


def alertas(ahora=None) -> list[dict]:
    """Alertas para el encargado (RF-11): lotes en rojo y lotes que esperan en cola sobre el umbral de su estación."""
    ahora = ahora or timezone.now()
    salida = []
    for e in Estacion.objects.filter(activo=True):
        actual = en_curso(e)
        if actual is not None:
            sem = estado_semaforo(actual, ahora)
            if sem["color"] == calculos.ROJO:
                salida.append({"tipo": "ROJO", "estacion": e.nombre, "lote": actual.id, "orden": actual.detalle_item_orden.orden_id,
                               "tarea": actual.tarea_item.tarea.nombre, "segundos": sem["transcurrido"],
                               "esperado": sem["esperado"],
                               "detalle": f"{actual.tarea_item.tarea.nombre} lleva {int(sem['transcurrido'])} s "
                                          f"(esperado {sem['esperado']} s)"})
        for lote in cola(e):
            espera = (ahora - lote.hora_inicio_espera).total_seconds()
            if espera > e.umbral_alerta_tiempo and lote.detalle_item_orden.orden.origen != OrigenOrden.TANDA:
                salida.append({"tipo": "COLA", "estacion": e.nombre, "lote": lote.id,
                               "orden": lote.detalle_item_orden.orden_id, "tarea": lote.tarea_item.tarea.nombre,
                               "segundos": espera, "esperado": e.umbral_alerta_tiempo,
                               "detalle": f"{lote.tarea_item.tarea.nombre} espera {int(espera)} s en la cola "
                                          f"(umbral {e.umbral_alerta_tiempo} s)"})
    return salida


def estacion_final_de_item(item) -> Estacion | None:
    """Estación del último paso de la receta del ítem (donde se entrega, por ejemplo Despacho)."""
    pasos = TareaItem.objects.filter(item=item, sucesoras__isnull=True)
    te = (TareaEstacion.objects.filter(tarea__in=[p.tarea_id for p in pasos], estacion__activo=True)
          .select_related("estacion").order_by("id").first())
    return te.estacion if te else None


def holding_vigente(ahora=None) -> list[dict]:
    """Ítems almacenados que aún no vencen, con su hora límite, y la estación donde se muestran."""
    ahora = ahora or timezone.now()
    filas = []
    for a in (ItemAlmacenado.objects.filter(cantidad_disponible__gt=0, hora_merma__gt=ahora)
              .select_related("item").order_by("hora_merma")):
        est = estacion_final_de_item(a.item)
        filas.append({"id": a.id, "item": a.item.nombre, "cantidad": a.cantidad_disponible,
                      "hora_almacenado": a.hora_almacenado, "hora_merma": a.hora_merma,
                      "segundos_restantes": (a.hora_merma - ahora).total_seconds(),
                      "estacion": est.id if est else None})
    return filas


# ---------------------------------------------------------------- marcas por revisar (RF-06)
FACTOR_LOTE_ABIERTO = 3       # un lote en curso por más de 3 veces su tiempo esperado probablemente no se terminó
SEGUNDOS_PULSACION_DOBLE = 5  # inicio y término casi seguidos: probable doble pulsación


def marcas_por_revisar(ahora=None) -> list[dict]:
    """Marcas sospechosas del día que el encargado debería revisar y corregir (RF-06).

    - ABIERTA: lote en curso por más de 3 veces su tiempo esperado (el operario olvidó terminarlo).
    - DOBLE: lote iniciado y terminado en menos de 5 s (pulsación doble; se puede reabrir o anular).
    Un lote que ya tiene una corrección posterior no se vuelve a mostrar.
    """
    ahora = ahora or timezone.now()
    inicio_dia = timezone.localtime(ahora).replace(hour=0, minute=0, second=0, microsecond=0)
    corregidos = set(BitacoraEvento.objects.filter(tipo_evento=TipoEvento.CORRECCION, hora_servidor__gte=inicio_dia)
                     .values_list("actividad_tarea_id", flat=True))
    salida = []

    def fila(tipo, lote, problema):
        return {"tipo": tipo, "lote": lote.id, "orden": lote.detalle_item_orden.orden_id,
                "estacion": lote.estacion.nombre, "tarea": lote.tarea_item.tarea.nombre,
                "cantidad": lote.cantidad_unidades, "hora": lote.hora_fin or lote.hora_inicio, "problema": problema,
                "campo_sugerido": "hora_fin"}

    base = ActividadTarea.objects.select_related("estacion", "tarea_item__tarea", "detalle_item_orden")
    for lote in base.filter(hora_inicio__isnull=False, hora_fin__isnull=True):
        esperado = tiempo_esperado(lote, lote.hora_inicio)
        transcurrido = (ahora - lote.hora_inicio).total_seconds()
        if lote.id not in corregidos and esperado and transcurrido > FACTOR_LOTE_ABIERTO * esperado:
            salida.append(fila("ABIERTA", lote, f"Lote abierto {int(transcurrido // 60)} min "
                                                f"(esperado {esperado} s): ¿se olvidó terminar?"))
    for lote in base.filter(hora_inicio__gte=inicio_dia, hora_fin__isnull=False):
        duracion = (lote.hora_fin - lote.hora_inicio).total_seconds()
        if lote.id not in corregidos and duracion < SEGUNDOS_PULSACION_DOBLE:
            salida.append(fila("DOBLE", lote, f"Iniciado y terminado en {duracion:.1f} s: posible pulsación doble"))
    return sorted(salida, key=lambda f: f["hora"])
