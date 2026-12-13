"""Parámetros que el administrador puede cambiar sin modificar el código (RF-11, RF-15, RF-16, RF-10).

Se guardan en un archivo JSON (`ajustes_shiftops.json`, o la ruta de la variable SHIFTOPS_AJUSTES) y se leen en
cada uso, por lo que un cambio se aplica de inmediato y sin reiniciar el servidor. No es una tabla del modelo de
datos: son valores de configuración del sistema, no registros de la operación.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from django.conf import settings

_candado = threading.Lock()

DEFECTOS = {
    "semaforo_verde": 0.10,        # exceso sobre el tiempo esperado hasta el cual la tarea está en verde
    "semaforo_amarillo": 0.25,     # exceso hasta el cual está en amarillo; sobre este valor, rojo
    "umbral_utilizacion": 0.85,    # utilización de la estación sobre la cual se recomienda reforzar
    "incremento": 0.10,            # porcentaje de incremento aplicado a la proyección (RF-16)
}

ETIQUETAS = {
    "semaforo_verde": "Semáforo: límite del verde (fracción sobre lo esperado)",
    "semaforo_amarillo": "Semáforo: límite del amarillo (fracción sobre lo esperado)",
    "umbral_utilizacion": "Utilización que activa la recomendación de refuerzo (fracción)",
    "incremento": "Incremento aplicado a la proyección (fracción)",
}


class AjusteInvalido(ValueError):
    """Valor de configuración rechazado por la validación (rango o relación entre umbrales)."""
    pass


def _ruta() -> Path:
    """Archivo de ajustes: variable SHIFTOPS_AJUSTES o backend/ajustes_shiftops.json (no se versiona)."""
    return Path(os.environ.get("SHIFTOPS_AJUSTES") or settings.BASE_DIR / "ajustes_shiftops.json")


def _valores_iniciales() -> dict:
    """Valores por defecto, sobrescritos por los de settings.SHIFTOPS si existen."""
    valores = dict(DEFECTOS)
    base = getattr(settings, "SHIFTOPS", {})
    if "SEMAFORO_VERDE" in base:
        valores["semaforo_verde"] = base["SEMAFORO_VERDE"]
    if "SEMAFORO_AMARILLO" in base:
        valores["semaforo_amarillo"] = base["SEMAFORO_AMARILLO"]
    return valores


def obtener() -> dict:
    """Valores vigentes: los de settings, reemplazados por los del archivo si existe y es válido."""
    valores = _valores_iniciales()
    try:
        guardado = json.loads(_ruta().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return valores
    if isinstance(guardado, dict):
        for k in DEFECTOS:
            v = guardado.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                valores[k] = float(v)
    return valores


def obtener_uno(nombre: str) -> float:
    """Valor actual de un ajuste; se lee en cada uso, por eso un cambio se aplica sin reiniciar (RNF-09)."""
    return obtener()[nombre]


def validar(nuevos: dict) -> dict:
    """Valida los valores propuestos; devuelve el conjunto completo resultante."""
    desconocidos = set(nuevos) - set(DEFECTOS)
    if desconocidos:
        raise AjusteInvalido(f"Parámetros desconocidos: {', '.join(sorted(desconocidos))}")
    valores = obtener()
    for k, v in nuevos.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise AjusteInvalido(f"«{k}» debe ser un número")
        valores[k] = float(v)
    if not 0 <= valores["semaforo_verde"] < valores["semaforo_amarillo"] <= 5:
        raise AjusteInvalido("Debe cumplirse 0 ≤ verde < amarillo ≤ 5 (como fracción: 0,10 equivale a 10 %)")
    if not 0 < valores["umbral_utilizacion"] <= 1:
        raise AjusteInvalido("La utilización debe estar entre 0 y 1")
    if not 0 <= valores["incremento"] <= 5:
        raise AjusteInvalido("El incremento debe estar entre 0 y 5 (0,10 equivale a 10 %)")
    return valores


def guardar(nuevos: dict) -> dict:
    """Valida y guarda los ajustes de forma atómica: escribe un archivo temporal y lo reemplaza, bajo un candado,
    para que una lectura concurrente nunca vea un archivo a medio escribir.
    """
    valores = validar(nuevos)
    with _candado:
        ruta = _ruta()
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(valores, indent=2), encoding="utf-8")
        tmp.replace(ruta)
    return valores
