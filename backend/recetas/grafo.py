"""GrafoReceta (vista lógica, Figura 2): pasos de un producto, dependencias entre ellos y tiempos esperados.

Valida que no haya ciclos (RF-02), entrega un orden de ejecución y calcula la ruta crítica esperada: el tiempo
esperado del producto respeta las dependencias, por lo que las tareas en paralelo no se suman (RF-14, RF-09).
"""
from __future__ import annotations

from analisis import calculos

from .models import DependenciaTareaItem, Franja, TareaItem, TiempoEsperado


class GrafoReceta:
    """Grafo dirigido y acíclico de los pasos de un producto, cargado una vez para varias consultas."""
    def __init__(self, item):
        from operacion.models import TareaEstacion
        self.item = item
        self.pasos: list[TareaItem] = list(TareaItem.objects.filter(item=item).select_related("tarea").order_by("id"))
        self.dependencias: dict[int, list[int]] = {}
        for d in DependenciaTareaItem.objects.filter(tarea_item__item=item).order_by("id"):
            self.dependencias.setdefault(d.tarea_item_id, []).append(d.tarea_predecesora_id)
        self.tiempos_esperados: dict[tuple[int, str], TiempoEsperado] = {
            (t.tarea_item_id, t.franja_horaria): t for t in TiempoEsperado.objects.filter(tarea_item__item=item)}
        self.estacion_de: dict[int, str] = {}
        for p in self.pasos:
            te = TareaEstacion.objects.filter(tarea=p.tarea).select_related("estacion").order_by("id").first()
            self.estacion_de[p.id] = te.estacion.nombre if te else "Sin estación"

    @property
    def ids(self) -> list[int]:
        """Id de cada paso (Tarea_Item) del producto."""
        return [p.id for p in self.pasos]

    def validar_ciclos(self, nueva: tuple[int, int] | None = None, excluir: int | None = None) -> bool:
        """True si la receta no tiene ciclos.

        `nueva` = (paso, predecesora) es la dependencia que se quiere crear o dejar tras una modificación.
        `excluir` es el Id de la dependencia que se está modificando: su relación anterior no se considera, porque
        dejará de existir al guardar (así, cambiar «A depende de B» por «A depende de C» no da un falso ciclo).
        """
        if excluir is None:
            deps = {k: list(v) for k, v in self.dependencias.items()}
        else:
            deps = {}
            for d in DependenciaTareaItem.objects.filter(tarea_item__item=self.item).exclude(pk=excluir):
                deps.setdefault(d.tarea_item_id, []).append(d.tarea_predecesora_id)
        if nueva is not None:
            deps.setdefault(nueva[0], []).append(nueva[1])
        try:
            calculos.orden_topologico(self.ids, deps)
            return True
        except calculos.CicloEnReceta:
            return False

    def orden_ejecucion(self) -> list[int]:
        """Pasos en un orden que respeta las dependencias (orden topológico)."""
        return calculos.orden_topologico(self.ids, self.dependencias)

    def tiempo_esperado(self, paso_id: int, franja: str) -> int | None:
        """Duración esperada del paso en la franja, o None si no está definida."""
        t = self.tiempos_esperados.get((paso_id, franja))
        return t.duracion_esperada if t else None

    def ruta_critica(self, franja: str = Franja.PUNTA) -> dict | None:
        """Ruta crítica esperada de la franja; None si falta el tiempo esperado de algún paso."""
        if not self.pasos or any(self.tiempo_esperado(p.id, franja) is None for p in self.pasos):
            return None
        return calculos.ruta_critica({p.id: self.tiempo_esperado(p.id, franja) for p in self.pasos},
                                     self.dependencias, self.estacion_de)
