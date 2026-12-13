"""Simulador de órdenes del PMV (en la implementación real, las órdenes llegan desde el POS: IntegracionPOS).

Uso:
  python manage.py simular_ordenes --cantidad 5             # crea 5 órdenes ahora
  python manage.py simular_ordenes --cada 20 --cantidad 30  # una orden cada 20 s
"""
import time

from django.core.management.base import BaseCommand

from ordenes.fuentes import OrdenesSimuladas
from ordenes.servicios import ErrorOrden


class Command(BaseCommand):
    """python manage.py simular_ordenes --cantidad N [--cada S]"""
    help = "Genera órdenes simuladas (OrdenesSimuladas) y las registra por el mismo camino que las del POS"

    def add_arguments(self, parser):
        parser.add_argument("--cantidad", type=int, default=5)
        parser.add_argument("--cada", type=float, default=0, help="Segundos entre órdenes (0 = todas de inmediato)")
        parser.add_argument("--semilla", type=int, default=None)

    def handle(self, *args, cantidad, cada, semilla, **opts):
        fuente = OrdenesSimuladas(cantidad=1, semilla=semilla)
        for n in range(cantidad):
            try:
                lineas = fuente.obtener_ordenes()[0]
            except ErrorOrden as e:
                self.stderr.write(str(e))
                return
            orden = fuente.registrar_orden(lineas)
            resumen = ", ".join(f"{d.cantidad_items} {d.item.nombre}" for d in orden.detalles.select_related("item"))
            self.stdout.write(f"Orden #{orden.id}: {resumen}")
            if cada and n < cantidad - 1:
                time.sleep(cada)
