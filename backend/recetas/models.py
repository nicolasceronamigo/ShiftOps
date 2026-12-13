"""Recetas: Item, Tarea, Tarea_Item, Dependencia_Tarea_Item y Tiempo_Esperado."""
from django.db import models


class Item(models.Model):
    """Producto del menú. `activo` es baja lógica: un ítem inactivo no recibe órdenes y conserva su historial."""
    id = models.AutoField(primary_key=True, db_column="Id")
    nombre = models.CharField(max_length=80, unique=True, db_column="Nombre")
    # Baja lógica: un ítem inactivo no recibe órdenes nuevas, pero su historial se conserva.
    activo = models.BooleanField(default=True, db_column="Activo")

    class Meta:
        db_table = "Item"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Tarea(models.Model):
    """Catálogo de tareas (por ejemplo, «Cocinar carne»)."""
    id = models.AutoField(primary_key=True, db_column="Id")
    nombre = models.CharField(max_length=80, unique=True, db_column="Nombre")
    cantidad_lote = models.PositiveIntegerField(default=1, db_column="Cantidad_lote",
                                                help_text="Unidades máximas por lote")
    activo = models.BooleanField(default=True, db_column="Activo")

    class Meta:
        db_table = "Tarea"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class TareaItem(models.Model):
    """Paso de la receta: una tarea aplicada a un ítem."""
    id = models.AutoField(primary_key=True, db_column="Id")
    tarea = models.ForeignKey(Tarea, on_delete=models.PROTECT, db_column="Tarea_Id", related_name="pasos")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, db_column="Item_Id", related_name="pasos")

    class Meta:
        db_table = "Tarea_Item"
        unique_together = [("tarea", "item")]

    def __str__(self):
        return f"{self.item} · {self.tarea}"


class DependenciaTareaItem(models.Model):
    """tarea_item no puede comenzar hasta que termine tarea_predecesora."""
    id = models.AutoField(primary_key=True, db_column="Id")
    tarea_item = models.ForeignKey(TareaItem, on_delete=models.PROTECT, db_column="Tarea_Item_Id",
                                   related_name="dependencias")
    tarea_predecesora = models.ForeignKey(TareaItem, on_delete=models.PROTECT, db_column="Tarea_predecesora_Id",
                                          related_name="sucesoras")

    class Meta:
        db_table = "Dependencia_Tarea_Item"
        unique_together = [("tarea_item", "tarea_predecesora")]

    def __str__(self):
        return f"{self.tarea_predecesora} → {self.tarea_item}"


class Franja(models.TextChoices):
    """Tipo de franja horaria para los tiempos esperados: PUNTA o VALLE (horas en settings.SHIFTOPS)."""
    PUNTA = "PUNTA", "Punta"
    VALLE = "VALLE", "Valle"


class FuenteDato(models.TextChoices):
    """Origen del tiempo esperado (RF-14)."""
    LEVANTAMIENTO = "LEVANTAMIENTO", "Levantamiento en terreno"
    FICHA_TECNICA = "FICHA_TECNICA", "Ficha técnica"
    ESTIMACION = "ESTIMACION", "Estimación"


class TiempoEsperado(models.Model):
    """Duración esperada de un paso de receta en una franja (RF-14), con la fuente del dato:
    levantamiento en terreno, ficha técnica o estimación.
    """
    id = models.AutoField(primary_key=True, db_column="Id")
    tarea_item = models.ForeignKey(TareaItem, on_delete=models.PROTECT, db_column="Tarea_Item_id",
                                   related_name="tiempos_esperados")
    franja_horaria = models.CharField(max_length=10, choices=Franja.choices, db_column="franja_horaria")
    duracion_esperada = models.PositiveIntegerField(db_column="duracion_esperada", help_text="Segundos")
    fuente = models.CharField(max_length=20, choices=FuenteDato.choices, default=FuenteDato.ESTIMACION,
                              db_column="fuente")

    class Meta:
        db_table = "Tiempo_Esperado"
        unique_together = [("tarea_item", "franja_horaria")]

    def __str__(self):
        return f"{self.tarea_item} · {self.franja_horaria}: {self.duracion_esperada} s"
