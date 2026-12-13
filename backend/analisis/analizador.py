"""AnalizadorProceso (vista lógica, Figura 2): punto de entrada del análisis del proceso.

Agrupa los cálculos de la Vista 2 y del panel (estadísticas, acumulación, utilización, desviación, recomendaciones,
ruta crítica e indicadores) sobre un período y, opcionalmente, un origen de órdenes (POS o SIMULADA), y guarda el
ResumenEstadistico de cada estación por franja. Los cálculos puros están en analisis.calculos (pruebas unitarias,
RNF-08) y las consultas en analisis.servicios.
"""
from __future__ import annotations

from . import calculos, servicios


class AnalizadorProceso:
    def __init__(self, rango=None, origen: str | None = None, ahora=None):
        self.rango = rango
        self.origen = servicios.validar_origen(origen)
        self.ahora = ahora

    def _con_origen(self, funcion, *args, **kwargs):
        with servicios.con_origen(self.origen):
            return funcion(*args, **kwargs)

    def estadisticas(self, medida: str, por: str, incluir_tandas: bool = False) -> dict:
        """Estadísticas de una medida agrupadas por una dimensión (RF-12)."""
        return self._con_origen(servicios.estadisticas_agrupadas, medida, por, self.rango, incluir_tandas)

    def acumulacion(self) -> dict:
        """Máximo de lotes en cola por estación y franja de 15 min (RF-08)."""
        return self._con_origen(servicios.acumulacion, self.rango, self.ahora)

    def utilizacion(self) -> list[dict]:
        """Porcentaje de cada hora en que cada estación tuvo un lote en curso (RF-10)."""
        return self._con_origen(servicios.utilizacion_por_franja, self.rango, self.ahora)

    @staticmethod
    def desviacion(real: float, esperado: float) -> dict:
        """Desviación absoluta y porcentual de un valor real frente al esperado."""
        return calculos.desviacion(real, esperado)

    def recomendaciones(self) -> dict:
        """Recomendaciones de refuerzo con sus datos de respaldo y efecto de los cambios de dotación (RF-10)."""
        res = self._con_origen(servicios.recomendaciones, self.rango, self.ahora)
        res["dotacion"] = self._con_origen(servicios.comparar_dotacion)
        return res

    def ruta_critica(self, orden) -> dict:
        """Ruta crítica real y esperada de una orden (RF-09)."""
        return servicios.ruta_critica_orden(orden)

    def comparacion(self, fecha: str | None = None) -> dict:
        """Comparación real vs. esperado del día (RF-15, RF-18)."""
        return self._con_origen(servicios.comparacion, fecha, self.ahora)

    def indicadores(self) -> dict:
        """Indicadores del período para el panel y la Vista 2."""
        return self._con_origen(servicios.indicadores, self.rango, self.ahora)

    def generar_resumen(self) -> list:
        """Guarda o actualiza Resumen_Estadistico por estación y franja."""
        return self._con_origen(servicios.generar_resumen, self.rango, self.ahora)
