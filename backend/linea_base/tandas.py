"""Tanda (vista lógica, Figura 2): una parada de la freidora a capacidad máxima (RF-17, HU-16).

Las tandas planificadas se calculan desde la proyección y no tienen tabla propia. Cuando el operario inicia una
tanda con el botón, su ejecución se registra como una orden interna de origen TANDA con un lote (Actividad_Tarea).
El tiempo por porción es el tiempo de la tanda dividido por las porciones que se obtienen de ella.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class Tanda:
    """Una tanda calculada; `duracion_segundos` es real si ya se cocinó o esperada si se planifica."""
    insumo: str
    franja: str
    porciones: int
    hora_planificada: datetime | None = None
    duracion_segundos: float | None = None  # real (si ya se cocinó) o esperada (si se planifica)

    def tiempo_por_porcion(self) -> float | None:
        """Duración de la tanda dividida por sus porciones (RF-17); None si falta la duración."""
        if self.duracion_segundos is None or self.porciones <= 0:
            return None
        return round(self.duracion_segundos / self.porciones, 2)
