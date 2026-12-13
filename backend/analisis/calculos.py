"""Cálculos del proceso (funciones puras, sin base de datos).

Se mantienen separadas de la operación para poder probarlas con pruebas
unitarias (RNF-08). Todos los tiempos se expresan en segundos.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import datetime


# ---------------------------------------------------------------- tiempos (RF-07)
@dataclass
class MarcaActividad:
    """Horas de un lote, tomadas de Actividad_Tarea."""
    id: int
    estacion: str
    hora_inicio_espera: datetime | None
    hora_inicio: datetime | None
    hora_fin: datetime | None
    tiene_predecesoras: bool


def _seg(a: datetime | None, b: datetime | None) -> float | None:
    if a is None or b is None:
        return None
    return (b - a).total_seconds()


def tiempos_orden(hora_llegada: datetime, actividades: list[MarcaActividad]) -> dict:
    """Calcula los tres tiempos de una orden.

    - Tiempo en cola: desde la llegada hasta que comienza su primera tarea.
    - Tiempo operacional: desde que comienza la primera tarea hasta que termina la última;
      incluye el tiempo en cada estación y la espera secuencial entre tareas.
    - Tiempo de entrega: desde la llegada hasta que termina la última tarea (Despacho).
    """
    inicios = [a.hora_inicio for a in actividades if a.hora_inicio]
    completa = bool(actividades) and all(a.hora_fin for a in actividades)
    fin = max(a.hora_fin for a in actividades) if completa else None
    primer_inicio = min(inicios) if inicios else None

    por_actividad = []
    for a in actividades:
        por_actividad.append({
            "id": a.id,
            "estacion": a.estacion,
            "tiempo_en_estacion": _seg(a.hora_inicio, a.hora_fin),
            # Espera desde que el lote quedó disponible hasta que comenzó.
            # Sin predecesoras corresponde a espera en cola; con predecesoras, a espera secuencial.
            "espera": _seg(a.hora_inicio_espera, a.hora_inicio),
            "espera_secuencial": a.tiene_predecesoras,
        })
    return {
        "tiempo_en_cola": _seg(hora_llegada, primer_inicio),
        "tiempo_operacional": _seg(primer_inicio, fin),
        "tiempo_entrega": _seg(hora_llegada, fin),
        "actividades": por_actividad,
    }


# ---------------------------------------------------------------- semáforo (RF-11)
VERDE, AMARILLO, ROJO, GRIS = "VERDE", "AMARILLO", "ROJO", "GRIS"


def semaforo(transcurrido: float | None, esperado: float | None,
             limite_verde: float = 0.10, limite_amarillo: float = 0.25) -> str:
    """Verde si se supera el esperado en <= 10 %, amarillo hasta 25 %, rojo sobre 25 %."""
    if transcurrido is None or not esperado:
        return GRIS
    exceso = transcurrido / esperado - 1
    if exceso <= limite_verde + 1e-9:
        return VERDE
    if exceso <= limite_amarillo + 1e-9:
        return AMARILLO
    return ROJO


def desviacion(real: float, esperado: float) -> dict:
    """Desviación absoluta (segundos) y porcentual (RF-15)."""
    absoluta = real - esperado
    porcentual = absoluta / esperado * 100 if esperado else None
    return {"absoluta": absoluta, "porcentual": porcentual}


# ---------------------------------------------------------------- recetas y ruta crítica (RF-02, RF-09)
class CicloEnReceta(ValueError):
    """Las dependencias de la receta forman un ciclo: no existe un orden de ejecución válido."""
    pass


def orden_topologico(nodos: list, predecesoras: dict) -> list:
    """Devuelve un orden de ejecución válido; lanza CicloEnReceta si hay dependencias circulares."""
    pendientes = {n: set(predecesoras.get(n, [])) for n in nodos}
    orden = []
    listos = [n for n in nodos if not pendientes[n]]
    while listos:
        n = listos.pop(0)
        orden.append(n)
        for m in nodos:
            if n in pendientes[m]:
                pendientes[m].discard(n)
                if not pendientes[m] and m not in orden and m not in listos:
                    listos.append(m)
    if len(orden) != len(nodos):
        raise CicloEnReceta("La receta tiene dependencias circulares")
    return orden


def ruta_critica(duraciones: dict, predecesoras: dict, estacion_de: dict | None = None) -> dict:
    """Cadena de tareas dependientes de mayor duración y aporte de cada estación (RF-09)."""
    nodos = list(duraciones)
    fin_temprano, previo = {}, {}
    for n in orden_topologico(nodos, predecesoras):
        preds = predecesoras.get(n, [])
        if preds:
            p = max(preds, key=lambda x: fin_temprano[x])
            fin_temprano[n] = fin_temprano[p] + duraciones[n]
            previo[n] = p
        else:
            fin_temprano[n] = duraciones[n]
            previo[n] = None
    ultimo = max(nodos, key=lambda x: fin_temprano[x])
    camino = []
    while ultimo is not None:
        camino.append(ultimo)
        ultimo = previo[ultimo]
    camino.reverse()
    total = sum(duraciones[n] for n in camino)
    aporte = {}
    if estacion_de:
        for n in camino:
            aporte[estacion_de[n]] = aporte.get(estacion_de[n], 0) + duraciones[n] / total * 100
    return {"camino": camino, "total": total, "aporte_por_estacion": aporte}


# ---------------------------------------------------------------- línea base (RF-17, RF-18)
def bolsas_y_tandas(unidades_proyectadas: int, incremento: float, unidades_por_bolsa: int,
                    bolsas_por_parada: int) -> dict:
    """Bolsas = ⌈unidades × (1 + incremento) / unidades por bolsa⌉; tandas = ⌈bolsas / bolsas por parada⌉."""
    bolsas = math.ceil(round(unidades_proyectadas * (1 + incremento) / unidades_por_bolsa, 9))
    tandas = math.ceil(bolsas / bolsas_por_parada)
    return {"bolsas": bolsas, "tandas": tandas}


def saldo_inventario(bolsas_entregadas: int, bolsas_utilizadas: int) -> int:
    """Saldo = entregado − utilizado (positivo: sobrante; negativo: faltante)."""
    return bolsas_entregadas - bolsas_utilizadas


# ---------------------------------------------------------------- estadísticas (RF-12)
def estadisticas(valores: list[float]) -> dict:
    """Promedio, mediana, desviación estándar muestral, percentil 90 (interpolado), mínimo y máximo (RF-12)."""
    if not valores:
        return {"n": 0}
    ordenados = sorted(valores)
    p90 = statistics.quantiles(ordenados, n=10, method="inclusive")[8] if len(ordenados) > 1 else ordenados[0]
    return {
        "n": len(ordenados),
        "promedio": statistics.fmean(ordenados),
        "mediana": statistics.median(ordenados),
        "desviacion_estandar": statistics.stdev(ordenados) if len(ordenados) > 1 else 0.0,
        "percentil_90": p90,
        "minimo": ordenados[0],
        "maximo": ordenados[-1],
    }


def utilizacion(segundos_ocupada: float, segundos_franja: float) -> float:
    """Porcentaje del tiempo de la franja en que la estación tuvo un lote en curso (RF-10)."""
    return segundos_ocupada / segundos_franja * 100 if segundos_franja else 0.0


# ---------------------------------------------------------------- acumulación de cola (RF-08)
def acumulacion_cola(intervalos: list[tuple[datetime, datetime | None]], desde: datetime, hasta: datetime,
                     paso_segundos: int = 900) -> list[dict]:
    """Largo de la cola de una estación por franja de `paso_segundos` (15 min por defecto).

    Cada intervalo es (hora en que el lote quedó disponible, hora en que comenzó; None si sigue esperando).
    Para cada franja [a, b) devuelve el máximo de lotes esperando dentro de ella y los que quedan esperando
    al cierre (en el instante b).
    """
    from datetime import timedelta

    def largo(t: datetime) -> int:
        return sum(1 for s, e in intervalos if s <= t and (e is None or e > t))

    franjas = []
    a = desde
    while a < hasta:
        b = a + timedelta(seconds=paso_segundos)
        instantes = [a] + [s for s, _ in intervalos if a < s < b]
        franjas.append({"desde": a, "hasta": b, "maximo": max(largo(t) for t in instantes),
                        "al_cierre": largo(b)})
        a = b
    return franjas


def solapamiento(inicio: datetime, fin: datetime, desde: datetime, hasta: datetime) -> float:
    """Segundos en que el intervalo [inicio, fin] coincide con la ventana [desde, hasta]."""
    return max(0.0, (min(fin, hasta) - max(inicio, desde)).total_seconds())


# ---------------------------------------------------------------- ruta crítica real (RF-09)
@dataclass
class PasoReal:
    """Un paso de la receta de una orden, con las horas de sus lotes."""
    id: int
    tarea: str
    estacion: str
    primer_inicio: datetime | None
    fin: datetime | None
    predecesoras: list[int]


def ruta_critica_real(hora_llegada: datetime, pasos: list[PasoReal]) -> dict | None:
    """Cadena de pasos que determinó el tiempo de entrega y cuánto aportó cada estación.

    Parte del paso que terminó último y retrocede por la predecesora que terminó más tarde. El tramo de cada
    paso va desde el término del paso anterior de la cadena (o la llegada de la orden) hasta su propio término;
    la suma de los tramos es el tiempo de entrega. Cada tramo se divide en espera previa y tiempo en la estación.
    """
    terminados = {p.id: p for p in pasos if p.fin is not None and p.primer_inicio is not None}
    if not terminados or len(terminados) != len(pasos):
        return None  # la orden aún no termina
    actual = max(terminados.values(), key=lambda p: (p.fin, p.id))
    cadena = []
    while actual is not None:
        cadena.append(actual)
        preds = [terminados[i] for i in actual.predecesoras if i in terminados]
        actual = max(preds, key=lambda p: (p.fin, p.id)) if preds else None
    cadena.reverse()
    tramos, previo = [], hora_llegada
    for p in cadena:
        tramo = (p.fin - previo).total_seconds()
        en_estacion = (p.fin - p.primer_inicio).total_seconds()
        tramos.append({"paso": p.id, "tarea": p.tarea, "estacion": p.estacion, "tramo": tramo,
                       "espera": max(0.0, tramo - en_estacion), "en_estacion": min(en_estacion, tramo)})
        previo = p.fin
    total = sum(t["tramo"] for t in tramos)
    aporte: dict[str, float] = {}
    for t in tramos:
        aporte[t["estacion"]] = aporte.get(t["estacion"], 0.0) + (t["tramo"] / total * 100 if total else 0.0)
    return {"camino": tramos, "total": total, "aporte_por_estacion": aporte}


def semaforo_desviacion(porcentual: float | None, limite_verde: float = 0.10, limite_amarillo: float = 0.25) -> str:
    """Semáforo de una desviación porcentual (positiva o negativa): se evalúa su valor absoluto (RF-15)."""
    if porcentual is None:
        return GRIS
    magnitud = abs(porcentual) / 100
    if magnitud <= limite_verde + 1e-9:
        return VERDE
    if magnitud <= limite_amarillo + 1e-9:
        return AMARILLO
    return ROJO
