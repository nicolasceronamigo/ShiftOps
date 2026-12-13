"""Análisis del proceso: reportes estadísticos (RF-12), acumulación (RF-08), ruta crítica (RF-09),
utilización y recomendaciones (RF-10), y comparación de lo real con lo esperado (RF-15, RF-18).

Todos los reportes se calculan a partir de las horas de Actividad_Tarea y de Orden: no hay tiempos guardados.
Ningún reporte contiene datos de trabajadores (RNF-06): se mide la estación, no la persona.
"""
from __future__ import annotations

import csv
import io
import contextvars
import re
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from bitacora.models import BitacoraEvento, TipoEvento
from config import ajustes
from holding.models import Merma
from linea_base import servicios as linea_base
from linea_base.models import Insumo, LineaBaseProyeccion
from operacion.models import ActividadTarea, Estacion
from operacion.servicios import franja_de
from ordenes.models import Orden, OrigenOrden
from recetas.models import DependenciaTareaItem, TiempoEsperado

from . import calculos
from .models import ResumenEstadistico


class ParametroInvalido(ValueError):
    """Parámetro de reporte inválido (fecha, medida, dimensión u origen); responde 400."""
    pass


# Filtro de origen de las órdenes de clientes (SIMULADA o POS). Se fija por solicitud, sin pasarlo por cada función.
_ORIGEN = contextvars.ContextVar("origen_reportes", default=None)
ORIGENES = (OrigenOrden.SIMULADA, OrigenOrden.POS)


def validar_origen(origen: str | None) -> str | None:
    """Normaliza el filtro de origen: None (todas), POS o SIMULADA; cualquier otro valor se rechaza."""
    if origen in (None, "", "TODAS"):
        return None
    origen = origen.upper()
    if origen not in ORIGENES:
        raise ParametroInvalido("origen debe ser TODAS, " + " o ".join(ORIGENES))
    return origen


@contextmanager
def con_origen(origen: str | None):
    """Limita los reportes a las órdenes de ese origen (por ejemplo, solo las del POS real)."""
    token = _ORIGEN.set(validar_origen(origen))
    try:
        yield
    finally:
        _ORIGEN.reset(token)


def _de_clientes(qs, campo: str):
    """Excluye las tandas internas y aplica el filtro de origen vigente."""
    qs = qs.exclude(**{campo: OrigenOrden.TANDA})
    origen = _ORIGEN.get()
    return qs.filter(**{campo: origen}) if origen else qs


# ---------------------------------------------------------------- utilidades
def rango_de_fecha(texto: str | None) -> tuple[datetime, datetime] | None:
    """Día local completo [00:00, 24:00) de una fecha AAAA-MM-DD; None si no se indica."""
    if not texto:
        return None
    try:
        d = date.fromisoformat(texto)
    except ValueError:
        raise ParametroInvalido("La fecha debe tener el formato AAAA-MM-DD")
    zona = timezone.get_current_timezone()
    inicio = timezone.make_aware(datetime.combine(d, time.min), zona)
    fin = timezone.make_aware(datetime.combine(d + timedelta(days=1), time.min), zona)
    return inicio, fin


def rango_de_hoy() -> tuple[datetime, datetime]:
    """Rango [00:00, 24:00) del día actual en hora local."""
    return rango_de_fecha(timezone.localdate().isoformat())


def _redondear_15(hora: datetime, hacia_arriba: bool = False) -> datetime:
    """Redondea una hora al cuarto de hora (hacia abajo o hacia arriba) para las franjas de 15 min (RF-08)."""
    local = timezone.localtime(hora).replace(second=0, microsecond=0)
    local = local - timedelta(minutes=local.minute % 15)
    if hacia_arriba and local < timezone.localtime(hora):
        local += timedelta(minutes=15)
    return local


def _predecesoras_por_paso() -> dict[int, list[int]]:
    """Predecesoras de todos los pasos de receta, en una sola consulta."""
    preds: dict[int, list[int]] = {}
    for ti, p in DependenciaTareaItem.objects.values_list("tarea_item_id", "tarea_predecesora_id"):
        preds.setdefault(ti, []).append(p)
    return preds


def sanear_celda(valor):
    """Evita que una hoja de cálculo interprete como fórmula un texto que empieza con = + - @."""
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


def a_csv(columnas: list[str], filas: list[list]) -> str:
    """Genera un CSV con BOM (Excel lo abre con tildes) y neutraliza celdas que empiezan con = + - @ para evitar
    inyección de fórmulas al abrirlo.
    """
    salida = io.StringIO()
    escritor = csv.writer(salida, lineterminator="\n")
    escritor.writerow(columnas)
    for fila in filas:
        escritor.writerow([sanear_celda(c) if isinstance(c, str) else ("" if c is None else c) for c in fila])
    return "﻿" + salida.getvalue()  # BOM: Excel abre bien las tildes


# ---------------------------------------------------------------- datos base
def filas_lotes(rango=None, incluir_tandas: bool = False) -> list[dict]:
    """Un registro por lote terminado, con sus tiempos en segundos."""
    qs = (ActividadTarea.objects.filter(hora_inicio__isnull=False, hora_fin__isnull=False)
          .select_related("estacion", "tarea_item__tarea", "tarea_item__item", "detalle_item_orden__orden"))
    if not incluir_tandas or _ORIGEN.get():  # con un origen elegido solo cuentan las órdenes de ese origen
        qs = _de_clientes(qs, "detalle_item_orden__orden__origen")
    if rango:
        qs = qs.filter(hora_inicio__gte=rango[0], hora_inicio__lt=rango[1])
    con_predecesoras = set(DependenciaTareaItem.objects.values_list("tarea_item_id", flat=True))
    filas = []
    for a in qs:
        espera = (a.hora_inicio - a.hora_inicio_espera).total_seconds() if a.hora_inicio_espera else None
        filas.append({
            "lote": a.id, "tarea_item": a.tarea_item_id, "estacion": a.estacion.nombre,
            "tarea": a.tarea_item.tarea.nombre, "producto": a.tarea_item.item.nombre,
            "franja": linea_base.etiqueta_franja(a.hora_inicio), "tipo_franja": franja_de(a.hora_inicio),
            "cantidad": a.cantidad_unidades, "en_estacion": (a.hora_fin - a.hora_inicio).total_seconds(),
            "espera": espera, "secuencial": a.tarea_item_id in con_predecesoras,
            "es_tanda": a.detalle_item_orden.orden.origen == OrigenOrden.TANDA,
            "hora_inicio": a.hora_inicio, "hora_fin": a.hora_fin,
        })
    return filas


def filas_ordenes(rango=None) -> list[dict]:
    """Un registro por orden completa (no incluye las tandas internas), con sus tres tiempos."""
    qs = _de_clientes(Orden.objects.filter(hora_entrega__isnull=False), "origen")
    if rango:
        qs = qs.filter(hora_llegada__gte=rango[0], hora_llegada__lt=rango[1])
    ordenes = list(qs.prefetch_related("detalles__item"))
    lotes: dict[int, list] = {}
    con_predecesoras = set(DependenciaTareaItem.objects.values_list("tarea_item_id", flat=True))
    for a in (ActividadTarea.objects.filter(detalle_item_orden__orden__in=ordenes)
              .select_related("estacion", "detalle_item_orden")):
        lotes.setdefault(a.detalle_item_orden.orden_id, []).append(a)
    filas = []
    for o in ordenes:
        marcas = [calculos.MarcaActividad(a.id, a.estacion.nombre, a.hora_inicio_espera, a.hora_inicio, a.hora_fin,
                                          a.tarea_item_id in con_predecesoras) for a in lotes.get(o.id, [])]
        t = calculos.tiempos_orden(o.hora_llegada, marcas)
        filas.append({
            "orden": o.id, "productos": sorted({d.item.nombre for d in o.detalles.all()}),
            "franja": linea_base.etiqueta_franja(o.hora_llegada), "tipo_franja": franja_de(o.hora_llegada),
            "orden_cola": t["tiempo_en_cola"], "orden_operacional": t["tiempo_operacional"],
            "orden_entrega": t["tiempo_entrega"],
        })
    return filas


# ---------------------------------------------------------------- estadísticas (RF-12)
MEDIDAS = {
    "en_estacion": "Tiempo en estación (inicio a término del lote)",
    "espera_cola": "Espera en cola (lotes sin predecesoras: desde que quedan disponibles hasta que comienzan)",
    "espera_secuencial": "Espera secuencial (lotes con predecesoras: desde el término de la anterior hasta su inicio)",
    "orden_cola": "Tiempo en cola de la orden (llegada hasta su primera tarea)",
    "orden_operacional": "Tiempo operacional de la orden (primera tarea hasta el término de la última)",
    "orden_entrega": "Tiempo de entrega de la orden (llegada hasta que se completa en Despacho)",
}
DIMENSIONES_LOTE = ("estacion", "tarea", "producto", "franja", "tipo_franja")
DIMENSIONES_ORDEN = ("producto", "franja", "tipo_franja")
COLUMNAS_ESTADISTICAS = ["n", "promedio", "mediana", "desviacion_estandar", "percentil_90", "minimo", "maximo"]


def estadisticas_agrupadas(medida: str, por: str, rango=None, incluir_tandas: bool = False) -> dict:
    """Estadística (n, promedio, mediana, desviación estándar, percentil 90, mínimo y máximo) por grupo, en segundos."""
    if medida not in MEDIDAS:
        raise ParametroInvalido("Medida desconocida: " + ", ".join(MEDIDAS))
    de_orden = medida.startswith("orden_")
    permitidas = DIMENSIONES_ORDEN if de_orden else DIMENSIONES_LOTE
    if por not in permitidas:
        raise ParametroInvalido(f"Para «{medida}» solo se puede agrupar por: {', '.join(permitidas)}")
    grupos: dict[str, list[float]] = {}
    if de_orden:
        for f in filas_ordenes(rango):
            if f[medida] is None:
                continue
            etiquetas = f["productos"] if por == "producto" else [f[por]]
            for e in etiquetas:
                grupos.setdefault(e, []).append(f[medida])
    else:
        for f in filas_lotes(rango, incluir_tandas):
            if medida == "en_estacion":
                valor = f["en_estacion"]
            elif medida == "espera_cola":
                valor = f["espera"] if not f["secuencial"] else None
            else:
                valor = f["espera"] if f["secuencial"] else None
            if valor is not None:
                grupos.setdefault(f[por], []).append(valor)
    filas = [{"grupo": g, **calculos.estadisticas(v)} for g, v in sorted(grupos.items())]
    return {"medida": medida, "descripcion": MEDIDAS[medida], "por": por, "unidad": "segundos", "filas": filas}


def estadisticas_csv(res: dict) -> str:
    """Las mismas cifras del reporte de estadísticas, en CSV."""
    cols = [res["por"]] + COLUMNAS_ESTADISTICAS
    filas = [[f["grupo"]] + [round(f[c], 2) if isinstance(f.get(c), float) else f.get(c) for c in COLUMNAS_ESTADISTICAS]
             for f in res["filas"]]
    return a_csv(cols, filas)


# ---------------------------------------------------------------- acumulación (RF-08)
def acumulacion(rango=None, ahora=None, max_franjas: int = 96) -> dict:
    """Largo de la cola de cada estación en franjas de 15 minutos."""
    ahora = ahora or timezone.now()
    qs = _de_clientes(ActividadTarea.objects.filter(hora_inicio_espera__isnull=False),
                      "detalle_item_orden__orden__origen").select_related("estacion")
    if rango:
        qs = qs.filter(hora_inicio_espera__lt=rango[1]).exclude(hora_inicio__lt=rango[0])
    lotes = list(qs)
    estaciones = list(Estacion.objects.order_by("id"))
    if not lotes:
        return {"franja_minutos": 15, "estaciones": [{"estacion": e.nombre, "franjas": []} for e in estaciones]}
    desde = _redondear_15(min(l.hora_inicio_espera for l in lotes))
    ultimo = max([l.hora_inicio or l.hora_inicio_espera for l in lotes] + [ahora if any(l.hora_inicio is None for l in lotes) else desde])
    hasta = _redondear_15(ultimo, hacia_arriba=True)
    if hasta <= desde:
        hasta = desde + timedelta(minutes=15)
    if rango:
        desde, hasta = max(desde, rango[0]), min(hasta, rango[1])
    if hasta - desde > timedelta(minutes=15 * max_franjas):
        desde = hasta - timedelta(minutes=15 * max_franjas)
    salida = []
    for e in estaciones:
        intervalos = [(l.hora_inicio_espera, l.hora_inicio) for l in lotes if l.estacion_id == e.id]
        salida.append({"estacion": e.nombre, "franjas": calculos.acumulacion_cola(intervalos, desde, hasta)})
    return {"franja_minutos": 15, "estaciones": salida}


# ---------------------------------------------------------------- ruta crítica (RF-09)
def ruta_critica_orden(orden: Orden) -> dict:
    """Ruta crítica real y esperada de una orden, con el aporte de cada estación al tiempo total."""
    lotes = list(ActividadTarea.objects.filter(detalle_item_orden__orden=orden)
                 .select_related("estacion", "tarea_item__tarea", "tarea_item__item"))
    preds_todas = _predecesoras_por_paso()
    cfg_franja = franja_de(orden.hora_llegada)
    por_detalle: dict[int, dict[int, list[ActividadTarea]]] = {}
    for a in lotes:
        por_detalle.setdefault(a.detalle_item_orden_id, {}).setdefault(a.tarea_item_id, []).append(a)

    reales, esperadas = [], []
    for pasos_lotes in por_detalle.values():
        ids = set(pasos_lotes)
        item = next(iter(pasos_lotes.values()))[0].tarea_item.item.nombre
        preds = {i: [p for p in preds_todas.get(i, []) if p in ids] for i in ids}
        pasos = []
        for i, ls in pasos_lotes.items():
            terminado = all(l.hora_fin for l in ls)
            iniciado = all(l.hora_inicio for l in ls)
            pasos.append(calculos.PasoReal(
                id=i, tarea=ls[0].tarea_item.tarea.nombre, estacion=ls[0].estacion.nombre,
                primer_inicio=min(l.hora_inicio for l in ls) if iniciado else None,
                fin=max(l.hora_fin for l in ls) if terminado else None, predecesoras=preds[i]))
        real = calculos.ruta_critica_real(orden.hora_llegada, pasos)
        tiempos = dict(TiempoEsperado.objects.filter(tarea_item_id__in=ids, franja_horaria=cfg_franja)
                       .values_list("tarea_item_id", "duracion_esperada"))
        esperada = None
        if all(i in tiempos for i in ids):
            est_de = {p.id: p.estacion for p in pasos}
            r = calculos.ruta_critica({i: tiempos[i] for i in ids}, preds, est_de)
            nombre = {p.id: p.tarea for p in pasos}
            esperada = {"camino": [{"paso": i, "tarea": nombre[i], "estacion": est_de[i], "tramo": tiempos[i]}
                                   for i in r["camino"]],
                        "total": r["total"], "aporte_por_estacion": r["aporte_por_estacion"]}
        reales.append((item, real))
        esperadas.append((item, esperada))

    completas = [(i, r) for i, r in reales if r is not None]
    item_real, real = max(completas, key=lambda x: x[1]["total"]) if completas and len(completas) == len(reales) \
        else (None, None)
    con_esperada = [(i, e) for i, e in esperadas if e is not None]
    item_esp, esperada = max(con_esperada, key=lambda x: x[1]["total"]) if con_esperada else (None, None)
    diferencia = real["total"] - esperada["total"] if real and esperada and item_real == item_esp else None
    return {"orden": orden.id, "franja": cfg_franja,
            "completa": real is not None, "producto_real": item_real, "real": real,
            "producto_esperado": item_esp, "esperada": esperada, "diferencia_segundos": diferencia}


# ---------------------------------------------------------------- utilización y recomendaciones (RF-10)
def utilizacion_por_franja(rango=None, ahora=None) -> list[dict]:
    """Utilización de cada estación y espera promedio en cola, por franja horaria."""
    ahora = ahora or timezone.now()
    rango = rango or rango_de_hoy()
    filas = []
    for e in Estacion.objects.order_by("id"):
        base = ActividadTarea.objects.filter(estacion=e, hora_inicio__isnull=False, hora_inicio__lt=rango[1])
        if _ORIGEN.get():
            base = _de_clientes(base, "detalle_item_orden__orden__origen")
        lotes = list(base.select_related("detalle_item_orden__orden"))
        lotes = [l for l in lotes if (l.hora_fin or ahora) > rango[0]]
        esperas = list(_de_clientes(ActividadTarea.objects.filter(
            estacion=e, hora_inicio_espera__gte=rango[0], hora_inicio_espera__lt=rango[1]),
            "detalle_item_orden__orden__origen"))
        horas = sorted({timezone.localtime(max(l.hora_inicio, rango[0])).hour for l in lotes}
                       | {timezone.localtime(l.hora_inicio_espera).hour for l in esperas})
        for h in horas:
            h0 = timezone.localtime(rango[0]).replace(hour=h, minute=0)
            h1 = h0 + timedelta(hours=1)
            ventana = (min(h1, ahora) - h0).total_seconds()
            if ventana <= 0:
                continue
            ocupada = sum(calculos.solapamiento(l.hora_inicio, l.hora_fin or ahora, h0, min(h1, ahora)) for l in lotes)
            en_franja = [l for l in esperas if h0 <= l.hora_inicio_espera < h1]
            tiempos = [((l.hora_inicio or ahora) - l.hora_inicio_espera).total_seconds() for l in en_franja]
            filas.append({
                "estacion": e.nombre, "estacion_id": e.id, "franja": f"{h:02d}:00-{h:02d}:59",
                "utilizacion": round(calculos.utilizacion(ocupada, ventana), 1),
                "espera_promedio": round(sum(tiempos) / len(tiempos), 1) if tiempos else None,
                "lotes": len(en_franja), "dotacion": e.capacidad_personal, "umbral_espera": e.umbral_alerta_tiempo,
            })
    return filas


def recomendaciones(rango=None, ahora=None) -> dict:
    """Recomienda reforzar una estación cuando supera el umbral de utilización o de tiempo en cola en una franja."""
    umbral = ajustes.obtener_uno("umbral_utilizacion") * 100
    filas = utilizacion_por_franja(rango, ahora)
    recs = []
    for f in filas:
        motivos = []
        if f["utilizacion"] > umbral:
            motivos.append(f"utilización {f['utilizacion']:.0f} % sobre el umbral de {umbral:.0f} %")
        if f["espera_promedio"] is not None and f["espera_promedio"] > f["umbral_espera"]:
            motivos.append(f"espera promedio en cola {f['espera_promedio']:.0f} s sobre el umbral de {f['umbral_espera']} s")
        if motivos:
            recs.append({**f, "motivos": motivos,
                         "recomendacion": f"Reforzar {f['estacion']} en la franja {f['franja']} "
                                          f"(dotación actual: {f['dotacion']}): " + "; ".join(motivos) + "."})
    return {"umbral_utilizacion": umbral, "filas": filas, "recomendaciones": recs}


_CAMBIO = re.compile(r": (\d+) → (\d+)$")


def comparar_dotacion() -> list[dict]:
    """Tiempo en estación por unidad antes y después de cada cambio de dotación (RF-10)."""
    resultado = []
    for e in Estacion.objects.order_by("id"):
        cambios = list(BitacoraEvento.objects.filter(estacion=e, tipo_evento=TipoEvento.DOTACION)
                       .order_by("hora_servidor", "id"))
        if not cambios:
            continue
        lotes = [(l.hora_fin, (l.hora_fin - l.hora_inicio).total_seconds() / l.cantidad_unidades)
                 for l in _de_clientes(ActividadTarea.objects.filter(
                     estacion=e, hora_fin__isnull=False, hora_inicio__isnull=False),
                     "detalle_item_orden__orden__origen")]
        for i, c in enumerate(cambios):
            antes_desde = cambios[i - 1].hora_servidor if i > 0 else None
            despues_hasta = cambios[i + 1].hora_servidor if i + 1 < len(cambios) else None
            antes = [v for t, v in lotes if t < c.hora_servidor and (antes_desde is None or t >= antes_desde)]
            despues = [v for t, v in lotes if t >= c.hora_servidor and (despues_hasta is None or t < despues_hasta)]
            m = _CAMBIO.search(c.motivo_correccion)
            ant = sum(antes) / len(antes) if antes else None
            des = sum(despues) / len(despues) if despues else None
            resultado.append({
                "estacion": e.nombre, "hora": c.hora_servidor,
                "dotacion_anterior": int(m.group(1)) if m else None, "dotacion_nueva": int(m.group(2)) if m else None,
                "antes": {"n": len(antes), "segundos_por_unidad": round(ant, 1) if ant is not None else None},
                "despues": {"n": len(despues), "segundos_por_unidad": round(des, 1) if des is not None else None},
                "variacion_porcentual": round((des - ant) / ant * 100, 1) if ant and des is not None else None,
            })
    return resultado


# ---------------------------------------------------------------- comparación real vs esperado (RF-15, RF-18)
def _desviacion(real, esperado, simetrica: bool = True) -> dict:
    """Desviación absoluta y porcentual con semáforo.

    En los tiempos solo cuenta el exceso (terminar antes de lo esperado no es un atraso); en tandas e inventario se
    evalúa la magnitud de la diferencia, en ambos sentidos.
    """
    if real is None or not esperado:
        return {"absoluta": None, "porcentual": None, "semaforo": calculos.GRIS}
    d = calculos.desviacion(real, esperado)
    cfg = ajustes.obtener()
    if simetrica:
        color = calculos.semaforo_desviacion(d["porcentual"], cfg["semaforo_verde"], cfg["semaforo_amarillo"])
    else:
        color = calculos.semaforo(real, esperado, cfg["semaforo_verde"], cfg["semaforo_amarillo"])
    return {"absoluta": round(d["absoluta"], 2), "porcentual": round(d["porcentual"], 1), "semaforo": color}


def _promedio(valores):
    """Promedio de una lista, o None si está vacía."""
    return sum(valores) / len(valores) if valores else None


def comparacion_tiempos(rango) -> dict:
    """Tiempo en estación real frente al esperado, por tarea (producto), estación y tipo de franja."""
    esperados = {(ti, fr): d for ti, fr, d in TiempoEsperado.objects.values_list(
        "tarea_item_id", "franja_horaria", "duracion_esperada")}
    lotes = filas_lotes(rango)
    por_tarea: dict[tuple, list] = {}
    for f in lotes:
        por_tarea.setdefault((f["tarea_item"], f["tipo_franja"], f["producto"], f["tarea"], f["estacion"]), []).append(f)
    tareas, acum_est, acum_fr = [], {}, {}
    for (ti, franja, producto, tarea, estacion), fs in sorted(por_tarea.items(), key=lambda x: x[0][2:]):
        real = _promedio([f["en_estacion"] for f in fs])
        esperado = esperados.get((ti, franja))
        tareas.append({"producto": producto, "tarea": tarea, "estacion": estacion, "tipo_franja": franja, "n": len(fs),
                       "real": round(real, 1), "esperado": esperado, **_desviacion(real, esperado, False)})
        if esperado:
            for clave, acum in ((estacion, acum_est), (franja, acum_fr)):
                r = acum.setdefault(clave, {"real": [], "esperado": []})
                r["real"].extend(f["en_estacion"] for f in fs)
                r["esperado"].extend([esperado] * len(fs))

    def agregar(acum, campo):
        filas = []
        for clave, r in sorted(acum.items()):
            real, esp = _promedio(r["real"]), _promedio(r["esperado"])
            filas.append({campo: clave, "n": len(r["real"]), "real": round(real, 1), "esperado": round(esp, 1),
                          **_desviacion(real, esp, False)})
        return filas
    return {"por_tarea": tareas, "por_estacion": agregar(acum_est, "estacion"), "por_franja": agregar(acum_fr, "tipo_franja")}


def _estado_franja(inicio: datetime, ahora: datetime) -> str:
    """FUTURA, EN_CURSO o CERRADA: solo las franjas cerradas se evalúan con semáforo."""
    if inicio > ahora:
        return "FUTURA"
    return "EN_CURSO" if ahora < inicio + timedelta(hours=1) else "CERRADA"


def comparacion_produccion(rango, ahora=None) -> dict:
    """Tandas producidas frente a las proyectadas (RF-15) e inventario utilizado frente al entregado (RF-18)."""
    ahora = ahora or timezone.now()
    incremento = ajustes.obtener_uno("incremento")
    tandas, inventario = [], []
    base = timezone.localtime(rango[0])
    for insumo in Insumo.objects.filter(tarea_item__isnull=False).select_related("tarea_item__item"):
        for p in LineaBaseProyeccion.objects.filter(insumo=insumo).order_by("franja_horaria"):
            h = int(p.franja_horaria[:2])
            h0 = base.replace(hour=h, minute=0)
            h1 = h0 + timedelta(hours=1)
            estado = _estado_franja(h0, ahora)
            calc = calculos.bolsas_y_tandas(p.insumo_proyectado, incremento, insumo.unidades_por_bolsa,
                                            insumo.bolsas_por_parada)
            iniciadas = linea_base.tandas_iniciadas(insumo, h0, h1)
            terminadas = linea_base.tandas_producidas(insumo, h0, h1)   # producción efectiva (solo terminadas)
            cerrada = estado == "CERRADA"
            tandas.append({"insumo": insumo.codigo, "nombre": insumo.nombre, "franja": p.franja_horaria, "estado": estado,
                           "planificadas": calc["tandas"], "iniciadas": iniciadas, "producidas": terminadas,
                           "porciones_por_tanda": linea_base.porciones_por_tanda(insumo),
                           **linea_base.tiempo_por_porcion(insumo, h0, h1),
                           **(_desviacion(terminadas, calc["tandas"]) if cerrada else
                              {"absoluta": terminadas - calc["tandas"], "porcentual": None, "semaforo": calculos.GRIS})})
            utilizado = terminadas * insumo.bolsas_por_parada
            merma = sum(Merma.objects.filter(item=insumo.tarea_item.item, hora_registro__gte=h0, hora_registro__lt=h1)
                        .values_list("cantidad", flat=True))
            saldo = calculos.saldo_inventario(p.inventario_entregado, utilizado)
            inventario.append({
                "insumo": insumo.codigo, "nombre": insumo.nombre, "franja": p.franja_horaria, "estado": estado,
                "entregado": p.inventario_entregado, "bolsas_esperadas": calc["bolsas"], "utilizado": utilizado,
                "saldo": saldo, "situacion": "SOBRANTE" if saldo > 0 else ("FALTANTE" if saldo < 0 else "EXACTO"),
                "merma_porciones": merma, "merma_bolsas": round(merma / insumo.unidades_por_bolsa, 2),
                **(_desviacion(utilizado, p.inventario_entregado) if cerrada and p.inventario_entregado else
                   {"absoluta": utilizado - p.inventario_entregado, "porcentual": None, "semaforo": calculos.GRIS})})
    return {"tandas": tandas, "inventario": inventario}


def comparacion(fecha: str | None = None, ahora=None) -> dict:
    """Comparación real vs. esperado del día (RF-15, RF-18): tiempos, tandas e inventario."""
    rango = rango_de_fecha(fecha) or rango_de_hoy()
    cfg = ajustes.obtener()
    return {"fecha": timezone.localtime(rango[0]).date().isoformat(), "incremento": cfg["incremento"],
            "semaforo": {"verde": cfg["semaforo_verde"], "amarillo": cfg["semaforo_amarillo"]},
            "tiempos": comparacion_tiempos(rango), **comparacion_produccion(rango, ahora)}


def comparacion_csv(res: dict, seccion: str) -> str:
    """Una sección de la comparación (tiempos, tandas o inventario) en CSV."""
    if seccion == "tiempos":
        cols = ["producto", "tarea", "estacion", "tipo_franja", "n", "real_s", "esperado_s", "desv_abs_s", "desv_pct",
                "semaforo"]
        filas = [[f["producto"], f["tarea"], f["estacion"], f["tipo_franja"], f["n"], f["real"], f["esperado"],
                  f["absoluta"], f["porcentual"], f["semaforo"]] for f in res["tiempos"]["por_tarea"]]
    elif seccion == "tandas":
        cols = ["insumo", "franja", "planificadas", "iniciadas", "producidas", "desv_abs", "desv_pct", "semaforo",
                "porciones_por_tanda", "tanda_real_s", "tanda_esperada_s", "porcion_real_s", "porcion_esperada_s"]
        filas = [[f["insumo"], f["franja"], f["planificadas"], f["iniciadas"], f["producidas"], f["absoluta"],
                  f["porcentual"], f["semaforo"], f["porciones_por_tanda"], f["duracion_tanda_real"],
                  f["duracion_tanda_esperada"], f["segundos_por_porcion_real"], f["segundos_por_porcion_esperado"]]
                 for f in res["tandas"]]
    elif seccion == "inventario":
        cols = ["insumo", "franja", "entregado", "utilizado", "saldo", "situacion", "merma_porciones", "merma_bolsas",
                "desv_pct", "semaforo"]
        filas = [[f["insumo"], f["franja"], f["entregado"], f["utilizado"], f["saldo"], f["situacion"],
                  f["merma_porciones"], f["merma_bolsas"], f["porcentual"], f["semaforo"]] for f in res["inventario"]]
    else:
        raise ParametroInvalido("Sección desconocida: tiempos, tandas o inventario")
    return a_csv(cols, filas)


# ---------------------------------------------------------------- resumen guardado (Resumen_Estadistico)
@transaction.atomic
def generar_resumen(rango=None, ahora=None) -> list[ResumenEstadistico]:
    """Guarda, por estación y franja horaria del día, el promedio, el percentil 90 y la utilización."""
    rango = rango or rango_de_hoy()
    util = {(f["estacion_id"], f["franja"]): f["utilizacion"] for f in utilizacion_por_franja(rango, ahora)}
    por_clave: dict[tuple, list[float]] = {}
    estaciones = {e.nombre: e for e in Estacion.objects.all()}
    for f in filas_lotes(rango, incluir_tandas=True):
        por_clave.setdefault((estaciones[f["estacion"]].id, f["franja"]), []).append(f["en_estacion"])
    creados = []
    for (estacion_id, franja), valores in sorted(por_clave.items()):
        est = calculos.estadisticas(valores)
        r, _ = ResumenEstadistico.objects.update_or_create(
            estacion_id=estacion_id, franja_horaria=franja,
            defaults={"promedio_tiempo": est["promedio"], "percentil_90": est["percentil_90"],
                      "porcentaje_utilizacion": util.get((estacion_id, franja), 0.0)})
        creados.append(r)
    return creados


# ---------------------------------------------------------------- indicadores del turno (Panel y Vista 2)
def _esperado_por_orden(orden_ids: list[int], franja_de_orden: dict[int, str]) -> dict[int, float]:
    """Tiempo esperado de cada orden: la mayor ruta crítica esperada entre sus productos (se preparan en paralelo)."""
    from recetas.grafo import GrafoReceta
    from recetas.models import Item
    cache: dict[tuple[int, str], float | None] = {}
    esperado: dict[int, float] = {}
    items_por_orden: dict[int, set[int]] = {}
    from ordenes.models import DetalleItemOrden
    for o, i in DetalleItemOrden.objects.filter(orden_id__in=orden_ids).values_list("orden_id", "item_id"):
        items_por_orden.setdefault(o, set()).add(i)
    items = Item.objects.in_bulk({i for s in items_por_orden.values() for i in s})
    for o, ids in items_por_orden.items():
        totales = []
        for i in ids:
            clave = (i, franja_de_orden[o])
            if clave not in cache:
                r = GrafoReceta(items[i]).ruta_critica(clave[1])
                cache[clave] = r["total"] if r else None
            totales.append(cache[clave])
        if totales and all(t is not None for t in totales):
            esperado[o] = max(totales)
    return esperado


def indicadores(rango=None, ahora=None) -> dict:
    """Indicadores del período: órdenes, los tres tiempos promedio frente a lo esperado, alertas y merma."""
    from operacion import servicios as operacion
    ahora = ahora or timezone.now()
    rango = rango or rango_de_hoy()
    ordenes = _de_clientes(Orden.objects.filter(hora_llegada__gte=rango[0], hora_llegada__lt=rango[1]), "origen")
    filas = filas_ordenes(rango)

    def prom(campo):
        v = [f[campo] for f in filas if f[campo] is not None]
        return round(sum(v) / len(v), 1) if v else None
    esperados = _esperado_por_orden([f["orden"] for f in filas], {f["orden"]: f["tipo_franja"] for f in filas})
    esperado = round(sum(esperados.values()) / len(esperados), 1) if esperados else None
    es_hoy = rango[0] <= ahora < rango[1]
    alertas = operacion.alertas(ahora) if es_hoy else []
    entregado = sum(LineaBaseProyeccion.objects.values_list("inventario_entregado", flat=True))
    merma_bolsas = 0.0
    for insumo in Insumo.objects.filter(tarea_item__isnull=False).select_related("tarea_item"):
        porciones = sum(Merma.objects.filter(item_id=insumo.tarea_item.item_id, hora_registro__gte=rango[0],
                                             hora_registro__lt=rango[1]).values_list("cantidad", flat=True))
        merma_bolsas += porciones / insumo.unidades_por_bolsa
    cola, operacional, entrega = prom("orden_cola"), prom("orden_operacional"), prom("orden_entrega")
    return {
        "desde": rango[0], "hasta": rango[1], "en_vivo": es_hoy,
        "ordenes": ordenes.count(), "ordenes_en_curso": ordenes.filter(hora_entrega__isnull=True).count(),
        "ordenes_completas": len(filas),
        "tiempo_en_cola": {"real": cola},
        # Esperado de la orden = ruta crítica esperada de sus productos (sin espera en cola).
        "tiempo_operacional": {"real": operacional, "esperado": esperado, **_desviacion(operacional, esperado, False)},
        "tiempo_entrega": {"real": entrega, "esperado": esperado, **_desviacion(entrega, esperado, False)},
        "alertas_rojas": sum(1 for a in alertas if a["tipo"] == "ROJO"),
        "alertas_cola": sum(1 for a in alertas if a["tipo"] == "COLA"),
        "merma": {"bolsas": round(merma_bolsas, 2), "entregadas": entregado,
                  "porcentaje": round(merma_bolsas / entregado * 100, 1) if entregado else None},
    }
