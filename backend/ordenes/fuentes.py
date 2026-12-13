"""Fuentes de órdenes (vista lógica, Figura 2): de dónde llegan las órdenes del local (RF-01).

FuenteOrdenes es abstracta. OrdenesSimuladas (PMV y demo) e IntegracionPOS (implementación real) entregan las
órdenes en el mismo formato y las registran por el mismo camino, así que pasar del simulador al POS no cambia el
resto del sistema. Cada orden queda con su origen (SIMULADA o POS).
"""
from __future__ import annotations

import random
from abc import ABC, abstractmethod

from django.utils import timezone

from recetas.models import Item

from .models import Orden, OrigenOrden
from .servicios import ErrorOrden, LineaOrden, registrar_orden


class FuenteOrdenes(ABC):
    origen: str = OrigenOrden.SIMULADA

    @abstractmethod
    def obtener_ordenes(self) -> list[list[LineaOrden]]:
        """Órdenes pendientes de registrar, cada una como una lista de líneas (producto y cantidad)."""

    def registrar_orden(self, lineas: list[LineaOrden], hora=None) -> Orden:
        """Registra la orden con el origen de la fuente, usa el holding y la desglosa en lotes."""
        return registrar_orden(lineas, hora_llegada=hora, origen=self.origen)

    def procesar(self) -> list[Orden]:
        """Obtiene las órdenes de la fuente y las registra; devuelve las órdenes creadas."""
        return [self.registrar_orden(lineas) for lineas in self.obtener_ordenes()]


class OrdenesSimuladas(FuenteOrdenes):
    """PMV: genera órdenes con los productos del menú. Los productos que salen de un insumo con proyección en la
    franja actual (por ejemplo, papas fritas) se eligen con más frecuencia, en proporción a lo proyectado."""
    origen = OrigenOrden.SIMULADA

    def __init__(self, cantidad: int = 1, semilla: int | None = None, ahora=None, pedidos: list[list[dict]] | None = None):
        """`pedidos` permite enviar órdenes de prueba ya armadas (mismo formato que el POS) en vez de generarlas."""
        self.cantidad = cantidad
        self.pedidos = pedidos
        self.rnd = random.Random(semilla)
        self.ahora = ahora  # None = hora actual en cada llamada

    def pesos(self) -> dict[int, float]:
        """Peso de cada producto activo al sortear: 1 más lo proyectado en la franja actual ÷ 100."""
        from linea_base.models import LineaBaseProyeccion
        from linea_base.servicios import etiqueta_franja
        items = Item.objects.filter(activo=True, pasos__isnull=False).distinct()
        pesos = {i.id: 1.0 for i in items}
        franja = etiqueta_franja(timezone.localtime(self.ahora or timezone.now()))
        for p in LineaBaseProyeccion.objects.filter(franja_horaria=franja, insumo__tarea_item__isnull=False) \
                .select_related("insumo__tarea_item"):
            item_id = p.insumo.tarea_item.item_id
            if item_id in pesos:
                pesos[item_id] += p.insumo_proyectado / 100
        return pesos

    def obtener_ordenes(self) -> list[list[LineaOrden]]:
        if self.pedidos is not None:
            return [[LineaOrden(l["item"], l["cantidad"], l.get("detalle", ""), l.get("total")) for l in pedido]
                    for pedido in self.pedidos]
        pesos = self.pesos()
        if not pesos:
            raise ErrorOrden("No hay productos activos con receta. Ejecute: python manage.py cargar_demo")
        ids, w = list(pesos), list(pesos.values())
        ordenes = []
        for _ in range(self.cantidad):
            elegidos = set(self.rnd.choices(ids, weights=w, k=self.rnd.randint(1, len(ids))))
            ordenes.append([LineaOrden(i, self.rnd.randint(1, 3)) for i in sorted(elegidos)])
        return ordenes


class IntegracionPOS(FuenteOrdenes):
    """Implementación real: adaptador entre el POS del local y ShiftOps. Recibe las órdenes ya enviadas por el POS
    al endpoint de órdenes (modo webhook) y traduce cada código de producto a su producto de ShiftOps."""
    origen = OrigenOrden.POS

    def __init__(self, pedidos: list[list[dict]], modo: str = "webhook"):
        self.pedidos = pedidos
        self.modo = modo

    @staticmethod
    def traducir_codigo(codigo_pos) -> Item:
        """El código de producto del POS corresponde al Id del producto en ShiftOps; uno desconocido se rechaza."""
        try:
            return Item.objects.get(pk=int(codigo_pos), activo=True)
        except (Item.DoesNotExist, TypeError, ValueError):
            raise ErrorOrden(f"Ítems desconocidos o inactivos: [{codigo_pos}]")

    def obtener_ordenes(self) -> list[list[LineaOrden]]:
        ordenes = []
        for pedido in self.pedidos:
            ordenes.append([LineaOrden(self.traducir_codigo(l["item"]).id, l["cantidad"], l.get("detalle", ""),
                                       l.get("total")) for l in pedido])
        return ordenes
