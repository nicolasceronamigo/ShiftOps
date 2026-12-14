"""Holding y merma (HU-17): los ítems terminados quedan almacenados hasta su hora límite y, si vencen sin usarse,
se registran como merma."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import ItemAlmacenado, Merma


@transaction.atomic
def procesar_mermas(hora=None) -> int:
    """Registra como merma los ítems del holding que vencieron sin usarse."""
    hora = hora or timezone.now()
    total = 0
    for alm in ItemAlmacenado.objects.select_for_update().filter(hora_merma__lte=hora, cantidad_disponible__gt=0):
        Merma.objects.create(item=alm.item, cantidad=alm.cantidad_disponible, hora_registro=hora)
        total += alm.cantidad_disponible
        alm.cantidad_disponible = 0
        alm.save(update_fields=["cantidad_disponible"])
    return total


_ULTIMO_PROCESO = {"t": None}


def procesar_mermas_si_corresponde(hora=None, cada_segundos: int = 5) -> int:
    """Versión para la consulta periódica de las pantallas: procesa las mermas como máximo cada pocos segundos."""
    hora = hora or timezone.now()
    ultimo = _ULTIMO_PROCESO["t"]
    if ultimo is not None and (hora - ultimo).total_seconds() < cada_segundos:
        return 0
    _ULTIMO_PROCESO["t"] = hora
    return procesar_mermas(hora)


@transaction.atomic
def almacenar_tanda(actividad, hora) -> ItemAlmacenado | None:
    """Al terminar una tanda de producción, deja las porciones obtenidas en el holding con su hora límite.

    La hora límite es la hora de término más la caducidad del insumo.
    """
    from linea_base.models import Insumo

    insumo = Insumo.objects.filter(tarea_item=actividad.tarea_item).first()
    if insumo is None:
        return None
    return ItemAlmacenado.objects.create(
        item=actividad.tarea_item.item, cantidad_disponible=actividad.cantidad_unidades,
        hora_almacenado=hora, hora_merma=hora + timedelta(minutes=insumo.caducidad_minutos))
