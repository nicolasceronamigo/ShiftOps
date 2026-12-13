"""Línea base (Vista 1): franjas, tandas planificadas (RF-17) e importación de la proyección (RF-16)."""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from analisis import calculos
from config import ajustes
from operacion.models import ActividadTarea, TareaEstacion
from ordenes.models import DetalleItemOrden, Orden, OrigenOrden

from .models import Insumo, LineaBaseProyeccion
from .tandas import Tanda

MAX_BYTES = 2 * 1024 * 1024
MAX_FILAS = 5000
_FRANJA = re.compile(r"^(\d{2}):00-(\d{2}):59$")
_CODIGO = re.compile(r"^[A-Za-z0-9_-]{1,20}$")


# ---------------------------------------------------------------- franjas
def etiqueta_franja(hora: datetime) -> str:
    """Franja de una hora de reloj, en hora local: «12:00-12:59»."""
    h = timezone.localtime(hora).hour
    return f"{h:02d}:00-{h:02d}:59"


def inicio_franja(hora: datetime) -> datetime:
    """Comienzo de la franja de una hora que contiene `hora` (hora local)."""
    return timezone.localtime(hora).replace(minute=0, second=0, microsecond=0)


def franja_valida(texto: str) -> bool:
    """True si el texto es una franja de una hora con formato HH:00-HH:59."""
    m = _FRANJA.match(texto or "")
    return bool(m) and m.group(1) == m.group(2) and 0 <= int(m.group(1)) <= 23


# ---------------------------------------------------------------- tandas (RF-17)
def porciones_por_tanda(insumo: Insumo) -> int:
    """Cada tanda se cocina a capacidad máxima: unidades por bolsa × bolsas por parada."""
    return insumo.unidades_por_bolsa * insumo.bolsas_por_parada


def estacion_de_insumo(insumo: Insumo):
    """Estación activa donde se cocinan las tandas del insumo (la principal de su paso de receta)."""
    if insumo.tarea_item_id is None:
        return None
    te = (TareaEstacion.objects.filter(tarea_id=insumo.tarea_item.tarea_id, estacion__activo=True)
          .select_related("estacion").order_by("id").first())
    return te.estacion if te else None


def _lotes_de_tanda(insumo: Insumo, desde: datetime, hasta: datetime):
    """Lotes de tandas del insumo (órdenes internas de origen TANDA) iniciados en el período."""
    return ActividadTarea.objects.filter(tarea_item=insumo.tarea_item, detalle_item_orden__orden__origen=OrigenOrden.TANDA,
                                         hora_inicio__gte=desde, hora_inicio__lt=hasta)


def tandas_iniciadas(insumo: Insumo, desde: datetime, hasta: datetime) -> int:
    """Tandas iniciadas en el período, terminadas o en curso. Se usa para planificar: una tanda en curso ya ocupa su
    lugar en el plan, así el botón no vuelve a iniciar la misma tanda."""
    return _lotes_de_tanda(insumo, desde, hasta).count()


def tandas_producidas(insumo: Insumo, desde: datetime, hasta: datetime) -> int:
    """Tandas terminadas en el período: la producción efectiva (RF-17). Una tanda en curso, o reabierta por una
    corrección, todavía no cuenta como producida."""
    return _lotes_de_tanda(insumo, desde, hasta).filter(hora_fin__isnull=False).count()


def duracion_esperada_tanda(insumo: Insumo, hora: datetime) -> int | None:
    """Tiempo esperado de una tanda: el tiempo esperado del paso que produce el insumo, en la franja de `hora`."""
    from operacion.servicios import franja_de
    from recetas.models import TiempoEsperado
    if insumo.tarea_item_id is None:
        return None
    te = TiempoEsperado.objects.filter(tarea_item_id=insumo.tarea_item_id, franja_horaria=franja_de(hora)).first()
    return te.duracion_esperada if te else None


def tandas_terminadas(insumo: Insumo, desde: datetime, hasta: datetime) -> list[Tanda]:
    """Tandas cocinadas (iniciadas y terminadas con el botón) en el período, con su duración real."""
    lotes = ActividadTarea.objects.filter(
        tarea_item=insumo.tarea_item, detalle_item_orden__orden__origen=OrigenOrden.TANDA,
        hora_inicio__gte=desde, hora_inicio__lt=hasta, hora_fin__isnull=False).order_by("hora_inicio")
    return [Tanda(insumo.codigo, etiqueta_franja(l.hora_inicio), l.cantidad_unidades, l.hora_inicio,
                  (l.hora_fin - l.hora_inicio).total_seconds()) for l in lotes]


def tiempo_por_porcion(insumo: Insumo, desde: datetime, hasta: datetime) -> dict:
    """Tiempo promedio de tanda y por porción, real y esperado, en el período (RF-17)."""
    reales = tandas_terminadas(insumo, desde, hasta)
    porciones = porciones_por_tanda(insumo)
    esperada = Tanda(insumo.codigo, etiqueta_franja(desde), porciones, desde, duracion_esperada_tanda(insumo, desde))
    prom = sum(t.duracion_segundos for t in reales) / len(reales) if reales else None
    real = Tanda(insumo.codigo, etiqueta_franja(desde), porciones, desde, prom)
    return {"duracion_tanda_real": round(prom, 1) if prom is not None else None,
            "duracion_tanda_esperada": esperada.duracion_segundos,
            "segundos_por_porcion_real": real.tiempo_por_porcion(),
            "segundos_por_porcion_esperado": esperada.tiempo_por_porcion()}


def tandas_planificadas(hora: datetime, incremento: float | None = None) -> list[dict]:
    """Tandas de la franja de `hora`, según la proyección y los datos del insumo (se calculan, no se guardan)."""
    incremento = ajustes.obtener_uno("incremento") if incremento is None else incremento
    desde = inicio_franja(hora)
    hasta = desde + timedelta(hours=1)
    filas = []
    for insumo in Insumo.objects.filter(tarea_item__isnull=False).select_related("tarea_item__item"):
        proy = LineaBaseProyeccion.objects.filter(insumo=insumo, franja_horaria=etiqueta_franja(hora)).first()
        estacion = estacion_de_insumo(insumo)
        if proy is None or estacion is None:
            continue
        calc = calculos.bolsas_y_tandas(proy.insumo_proyectado, incremento, insumo.unidades_por_bolsa,
                                        insumo.bolsas_por_parada)
        iniciadas = tandas_iniciadas(insumo, desde, hasta)
        producidas = tandas_producidas(insumo, desde, hasta)
        filas.append({
            "insumo": insumo.id, "codigo": insumo.codigo, "nombre": insumo.nombre,
            "item": insumo.tarea_item.item.nombre, "estacion": estacion.id, "franja": etiqueta_franja(hora),
            "porciones": porciones_por_tanda(insumo), "planificadas": calc["tandas"],
            "iniciadas": iniciadas, "producidas": producidas, "en_curso": iniciadas - producidas,
            "segundos_por_porcion_esperado": Tanda(insumo.codigo, etiqueta_franja(hora), porciones_por_tanda(insumo), desde,
                                                   duracion_esperada_tanda(insumo, desde)).tiempo_por_porcion(),
            "pendientes": max(0, calc["tandas"] - iniciadas),   # por iniciar
        })
    return filas


def tandas_pendientes_de_estacion(estacion, hora: datetime) -> list[dict]:
    """Tandas que aún faltan por iniciar en la estación durante la franja de `hora`."""
    return [t for t in tandas_planificadas(hora) if t["estacion"] == estacion.id and t["pendientes"] > 0]


@transaction.atomic
def iniciar_tanda(insumo_id: int, hora: datetime) -> ActividadTarea:
    """Registra el inicio de una tanda planificada: crea su orden interna, su detalle y su lote en curso."""
    insumo = Insumo.objects.select_related("tarea_item__item").get(pk=insumo_id)
    estacion = estacion_de_insumo(insumo)
    porciones = porciones_por_tanda(insumo)
    orden = Orden.objects.create(hora_llegada=hora, hora_inicio_cola=hora, origen=OrigenOrden.TANDA)
    detalle = DetalleItemOrden.objects.create(
        orden=orden, item=insumo.tarea_item.item, cantidad_items=porciones,
        detalle=f"Tanda {insumo.codigo} {etiqueta_franja(hora)}")
    return ActividadTarea.objects.create(
        tarea_item=insumo.tarea_item, estacion=estacion, detalle_item_orden=detalle, cantidad_unidades=porciones,
        hora_inicio_espera=hora, hora_inicio=hora)


# ---------------------------------------------------------------- importación (RF-16)
_ALIAS = {
    "codigo": "codigo", "cod": "codigo", "codigo_insumo": "codigo",
    "nombre": "nombre", "insumo": "nombre",
    "unidad": "unidad", "unidad_inventario": "unidad", "unidad_de_inventario": "unidad",
    "franja": "franja", "franja_horaria": "franja",
    "unidades": "unidades", "unidades_por_franja": "unidades", "insumo_proyectado": "unidades",
    "unidades_proyectadas": "unidades", "proyeccion": "unidades",
    "inventario_entregado": "entregado", "bolsas_entregadas": "entregado", "entregado": "entregado",
}


def _norm(texto) -> str:
    """Normaliza un encabezado (sin tildes, minúsculas, guiones bajos) para aceptar variantes de nombre de columna."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().strip().lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def _filas_csv(contenido: bytes) -> list[list]:
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = contenido.decode("latin-1")
    primera = texto.splitlines()[0] if texto.strip() else ""
    delim = ";" if primera.count(";") > primera.count(",") else ","
    return [fila for fila in csv.reader(io.StringIO(texto), delimiter=delim)]


def _filas_excel(contenido: bytes) -> list[list]:
    from openpyxl import load_workbook
    libro = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    try:
        hoja = libro.worksheets[0]
        return [list(f) for f in hoja.iter_rows(values_only=True)]
    finally:
        libro.close()


def _entero(valor, minimo=0, maximo=1_000_000):
    """Convierte una celda a entero dentro de un rango; rechaza vacíos, decimales y texto."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        raise ValueError("vacío")
    if isinstance(valor, float):
        if not valor.is_integer():
            raise ValueError("debe ser un número entero")
        valor = int(valor)
    n = int(str(valor).strip())
    if not minimo <= n <= maximo:
        raise ValueError(f"fuera de rango ({minimo} a {maximo})")
    return n


def importar_proyeccion(nombre_archivo: str, contenido: bytes) -> dict:
    """Importa la proyección horaria por insumo desde un CSV o Excel (RF-16).

    Columnas: codigo, nombre, unidad_inventario, franja (HH:00-HH:59) y unidades; opcional: inventario_entregado.
    Las filas válidas se cargan; los códigos desconocidos y las filas inválidas se informan y no se cargan.
    Los valores se tratan siempre como datos (nunca como instrucciones): el acceso a la base es por el ORM.
    """
    if len(contenido) > MAX_BYTES:
        raise ValueError("El archivo supera el máximo de 2 MB")
    extension = (nombre_archivo or "").lower().rsplit(".", 1)[-1]
    if extension == "csv":
        filas = _filas_csv(contenido)
    elif extension == "xlsx":
        try:
            filas = _filas_excel(contenido)
        except Exception as e:  # archivo dañado o que no es un libro de Excel
            raise ValueError("No se pudo leer el archivo Excel") from e
    else:
        raise ValueError("Formato no admitido: use un archivo .csv o .xlsx")
    filas = [f for f in filas if any(c not in (None, "") for c in f)]
    if not filas:
        raise ValueError("El archivo está vacío")
    if len(filas) - 1 > MAX_FILAS:
        raise ValueError(f"El archivo supera el máximo de {MAX_FILAS} filas")

    cols = {}
    for i, titulo in enumerate(filas[0]):
        destino = _ALIAS.get(_norm(titulo))
        if destino and destino not in cols:
            cols[destino] = i
    faltan = [c for c in ("codigo", "franja", "unidades") if c not in cols]
    if faltan:
        raise ValueError("Faltan columnas obligatorias: " + ", ".join(faltan))

    def celda(fila, nombre):
        i = cols.get(nombre)
        return fila[i] if i is not None and i < len(fila) else None

    insumos = {i.codigo: i for i in Insumo.objects.all()}
    errores, validas, vistos = [], [], set()
    for n, fila in enumerate(filas[1:], start=2):
        codigo = str(celda(fila, "codigo") or "").strip()
        franja = str(celda(fila, "franja") or "").strip()
        if not _CODIGO.match(codigo):
            errores.append({"fila": n, "codigo": codigo[:30], "motivo": "Código con formato inválido"})
            continue
        if codigo not in insumos:
            errores.append({"fila": n, "codigo": codigo, "motivo": "Código de insumo desconocido (no se carga)"})
            continue
        if not franja_valida(franja):
            errores.append({"fila": n, "codigo": codigo, "motivo": f"Franja inválida «{franja[:20]}» (use HH:00-HH:59)"})
            continue
        try:
            unidades = _entero(celda(fila, "unidades"))
            entregado = _entero(celda(fila, "entregado"), 0, 100000) if cols.get("entregado") is not None \
                and celda(fila, "entregado") not in (None, "") else None
        except ValueError as e:
            errores.append({"fila": n, "codigo": codigo, "motivo": f"Cantidad inválida: {e}"})
            continue
        if (codigo, franja) in vistos:
            errores.append({"fila": n, "codigo": codigo, "motivo": f"Franja {franja} repetida en el archivo"})
            continue
        vistos.add((codigo, franja))
        validas.append((insumos[codigo], franja, unidades, entregado))

    creadas = actualizadas = 0
    with transaction.atomic():
        for insumo, franja, unidades, entregado in validas:
            defaults = {"insumo_proyectado": unidades}
            if entregado is not None:
                defaults["inventario_entregado"] = entregado
            _, nueva = LineaBaseProyeccion.objects.update_or_create(insumo=insumo, franja_horaria=franja,
                                                                    defaults=defaults)
            creadas += nueva
            actualizadas += not nueva
    return {"filas_leidas": len(filas) - 1, "cargadas": creadas, "actualizadas": actualizadas,
            "rechazadas": len(errores), "errores": errores, "incremento": ajustes.obtener_uno("incremento")}
