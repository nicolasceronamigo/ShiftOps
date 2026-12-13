"""Dispositivos de entrada (vista lógica, Figura 2): de dónde viene la pulsación de una estación.

DispositivoEntrada es abstracta: el resto del sistema solo usa procesar_pulsacion(). En el PMV las teclas 1–6 del
teclado simulan los botones (TecladoSimulado); en la implementación real el receptor USB de los botones envía
F1–F6 (BotonInalambrico). Cambiar de dispositivo no modifica la lógica de colas, lotes ni bitácora (RF-04).
"""
from abc import ABC, abstractmethod

from . import servicios

TECLAS_VALIDAS = ("1", "2", "3", "4", "5", "6")
_FUNCION_A_TECLA = {f"F{n}": str(n) for n in range(1, 7)}


class DispositivoEntrada(ABC):
    """Fuente de pulsaciones asociada a una tecla."""

    def __init__(self, tecla_asignada: str):
        self.tecla_asignada = self.normalizar(str(tecla_asignada).strip()[:10])

    @staticmethod
    def normalizar(tecla: str) -> str:
        """Traduce la tecla recibida a la tecla de estación (1–6). Por defecto no cambia."""
        return tecla

    @abstractmethod
    def procesar_pulsacion(self, hora=None) -> dict:
        """Inicia o termina el lote de la estación de la tecla, con la hora del servidor."""


class TecladoSimulado(DispositivoEntrada):
    """PMV y demo: las teclas 1–6 del teclado del mini PC hacen de botones."""

    def procesar_pulsacion(self, hora=None) -> dict:
        """Registra la pulsación de la tecla 1–6 con la hora del servidor."""
        return servicios.procesar_pulsacion(self.tecla_asignada, hora)


class BotonInalambrico(DispositivoEntrada):
    """Implementación real: el receptor USB HID de los botones envía F1–F6, que equivalen a las teclas 1–6."""

    @staticmethod
    def normalizar(tecla: str) -> str:
        """F1–F6 del receptor USB equivalen a las teclas 1–6."""
        return _FUNCION_A_TECLA.get(tecla.upper(), tecla)

    def procesar_pulsacion(self, hora=None) -> dict:
        """Registra la pulsación del botón físico con la hora del servidor."""
        return servicios.procesar_pulsacion(self.tecla_asignada, hora)


def dispositivo_para(tecla: str) -> DispositivoEntrada:
    """F1–F6 llegan desde el receptor de los botones; el resto, desde el teclado."""
    t = str(tecla).strip()
    return BotonInalambrico(t) if t.upper() in _FUNCION_A_TECLA else TecladoSimulado(t)
