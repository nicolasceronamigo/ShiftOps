"""Recepción de órdenes (RF-01): registra la orden, usa el holding y la desglosa en lotes."""
from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from holding.models import ItemAlmacenado
from operacion.models import ActividadTarea, TareaEstacion
from recetas.models import DependenciaTareaItem, Item, TareaItem

from .models import DetalleItemOrden, Orden, OrigenOrden


class ErrorOrden(ValueError):
    """Orden rechazada (producto desconocido o inactivo, cantidad inválida); responde 400."""
    pass


@dataclass
class LineaOrden:
    """Una línea de la orden: producto, cantidad y, opcionalmente, detalle y total informados por el POS."""
    item_id: int
    cantidad: int
    detalle: str = ""
    total: float | None = None


def _consumir_holding(item: Item, cantidad: int, ahora) -> int:
    """Descuenta del holding los ítems listos que no han vencido (los más antiguos primero).

    Devuelve cuántas unidades se tomaron del holding.
    """
    tomadas = 0
    disponibles = (ItemAlmacenado.objects.select_for_update()
                   .filter(item=item, cantidad_disponible__gt=0, hora_merma__gt=ahora)
                   .order_by("hora_almacenado"))
    for almacenado in disponibles:
        if tomadas == cantidad:
            break
        usar = min(almacenado.cantidad_disponible, cantidad - tomadas)
        almacenado.cantidad_disponible -= usar
        almacenado.save(update_fields=["cantidad_disponible"])
        tomadas += usar
    return tomadas


def _estacion_para(tarea_item: TareaItem):
    """Primera estación configurada para la tarea (Tarea_Estacion)."""
    te = (TareaEstacion.objects.filter(tarea=tarea_item.tarea, tarea__activo=True, estacion__activo=True)
          .select_related("estacion").order_by("id").first())
    if te is None:
        raise ErrorOrden(f"La tarea «{tarea_item.tarea}» no tiene una estación activa asignada")
    return te.estacion


def _desglosar(detalle: DetalleItemOrden, desde_holding: int, ahora):
    """Crea los lotes (Actividad_Tarea) de cada paso de la receta del ítem.

    Las unidades de un mismo paso se agrupan en lotes de, como máximo, la cantidad por lote de la tarea.
    Los pasos finales (sin sucesoras, como Despacho) se hacen para toda la cantidad;
    los pasos de producción solo para lo que no salió del holding.
    """
    pasos = list(TareaItem.objects.filter(item=detalle.item).select_related("tarea"))
    if not pasos:
        raise ErrorOrden(f"El ítem «{detalle.item}» no tiene receta")
    ids = {p.id for p in pasos}
    preds = {p.id: set() for p in pasos}
    tiene_sucesoras = set()
    for dep in DependenciaTareaItem.objects.filter(tarea_item_id__in=ids):
        preds[dep.tarea_item_id].add(dep.tarea_predecesora_id)
        tiene_sucesoras.add(dep.tarea_predecesora_id)

    a_producir = detalle.cantidad_items - desde_holding
    creados: dict[int, list[ActividadTarea]] = {}
    for paso in pasos:
        final = paso.id not in tiene_sucesoras
        cantidad = detalle.cantidad_items if final else a_producir
        if cantidad <= 0:
            continue
        estacion = _estacion_para(paso)
        creados[paso.id] = [
            ActividadTarea(tarea_item=paso, estacion=estacion, detalle_item_orden=detalle, cantidad_unidades=n)
            for n in _partir(cantidad, paso.tarea.cantidad_lote)]
    for paso_id, lotes in creados.items():
        # Disponible de inmediato si ninguna de sus predecesoras tiene un lote en esta orden.
        libre = not (preds[paso_id] & set(creados))
        for act in lotes:
            if libre:
                act.hora_inicio_espera = ahora
            act.save()
    return [a for lotes in creados.values() for a in lotes]


def _partir(cantidad: int, maximo: int) -> list[int]:
    """Divide una cantidad en lotes de, como máximo, `maximo` unidades (Tarea.Cantidad_lote)."""
    maximo = max(1, maximo)
    completos, resto = divmod(cantidad, maximo)
    return [maximo] * completos + ([resto] if resto else [])


@transaction.atomic
def registrar_orden(lineas: list[LineaOrden], hora_llegada=None, origen: str = OrigenOrden.SIMULADA) -> Orden:
    """Registra una orden del POS o del simulador y la desglosa en lotes."""
    if not lineas:
        raise ErrorOrden("La orden no tiene ítems")
    ahora = hora_llegada or timezone.now()
    # Un ítem repetido se agrupa en un solo detalle (y sus unidades se agrupan en lotes por tarea).
    agrupadas: dict[int, LineaOrden] = {}
    for l in lineas:
        if l.cantidad <= 0:
            raise ErrorOrden("La cantidad debe ser mayor que cero")
        if l.item_id in agrupadas:
            agrupadas[l.item_id].cantidad += l.cantidad
        else:
            agrupadas[l.item_id] = LineaOrden(l.item_id, l.cantidad, l.detalle, l.total)
    items = Item.objects.filter(activo=True).in_bulk(agrupadas.keys())
    faltantes = set(agrupadas) - set(items)
    if faltantes:
        raise ErrorOrden(f"Ítems desconocidos o inactivos: {sorted(faltantes)}")

    orden = Orden.objects.create(hora_llegada=ahora, origen=origen)
    for item_id, linea in agrupadas.items():
        detalle = DetalleItemOrden.objects.create(
            orden=orden, item=items[item_id], cantidad_items=linea.cantidad,
            detalle=linea.detalle, total=linea.total)
        desde_holding = _consumir_holding(items[item_id], linea.cantidad, ahora)
        _desglosar(detalle, desde_holding, ahora)
    return orden
