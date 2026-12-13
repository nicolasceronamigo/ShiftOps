"""Operación: Estacion, Boton, Tarea_Estacion y Actividad_Tarea (lotes)."""
from django.db import models


class Estacion(models.Model):
    """Puesto de trabajo (Freidora, Plancha, ...). `capacidad_personal` es la dotación sin identificar personas
    (RNF-06) y `umbral_alerta_tiempo` los segundos que un lote puede esperar en cola antes de la alerta.
    """
    id = models.AutoField(primary_key=True, db_column="Id")
    nombre = models.CharField(max_length=60, unique=True, db_column="Nombre")
    # Segundos que un lote puede esperar en la cola antes de generar alerta.
    umbral_alerta_tiempo = models.PositiveIntegerField(default=120, db_column="umbral_alerta_tiempo")
    capacidad_personal = models.PositiveIntegerField(default=1, db_column="Capacidad_personal")
    activo = models.BooleanField(default=True, db_column="Activo")

    class Meta:
        db_table = "Estacion"
        ordering = ["id"]

    def __str__(self):
        return self.nombre

    def esta_disponible(self) -> bool:
        """Una estación activa procesa un lote a la vez: está disponible si no tiene uno en curso."""
        return self.activo and not self.actividades.filter(hora_inicio__isnull=False, hora_fin__isnull=True).exists()


class Boton(models.Model):
    """Tecla asignada a una estación (1 a 6); cada tecla pertenece a una sola estación."""
    id = models.AutoField(primary_key=True, db_column="Id")
    tecla_asignada = models.CharField(max_length=10, unique=True, db_column="tecla_asignada")
    estacion = models.ForeignKey(Estacion, on_delete=models.PROTECT, db_column="estacion_id", related_name="botones")

    class Meta:
        db_table = "Boton"

    def __str__(self):
        return f"Tecla {self.tecla_asignada} → {self.estacion}"


class TareaEstacion(models.Model):
    """Estaciones donde se puede realizar cada tarea del catálogo."""
    id = models.AutoField(primary_key=True, db_column="Id")
    tarea = models.ForeignKey("recetas.Tarea", on_delete=models.PROTECT, db_column="Tarea_Id",
                              related_name="estaciones")
    estacion = models.ForeignKey(Estacion, on_delete=models.PROTECT, db_column="Estacion_Id",
                                 related_name="tareas")

    class Meta:
        db_table = "Tarea_Estacion"
        unique_together = [("tarea", "estacion")]

    def __str__(self):
        return f"{self.tarea} en {self.estacion}"


class EstadoTarea(models.TextChoices):
    """Estados del lote. No se guardan: se deducen de sus horas (ver ActividadTarea.estado)."""
    BLOQUEADA = "BLOQUEADA", "Pendiente (esperando predecesoras)"
    EN_COLA = "EN_COLA", "Pendiente (disponible en cola)"
    EN_CURSO = "EN_CURSO", "En curso"
    TERMINADA = "TERMINADA", "Terminada"


class ActividadTarea(models.Model):
    """Lote de tareas iguales de una misma orden, ejecutado en una estación.

    El estado no se guarda: se deduce de las horas.
    """
    id = models.AutoField(primary_key=True, db_column="Id")
    tarea_item = models.ForeignKey("recetas.TareaItem", on_delete=models.PROTECT, db_column="Tarea_Item_Id",
                                   related_name="actividades")
    estacion = models.ForeignKey(Estacion, on_delete=models.PROTECT, db_column="Estacion_Id",
                                 related_name="actividades")
    detalle_item_orden = models.ForeignKey("ordenes.DetalleItemOrden", on_delete=models.PROTECT,
                                           db_column="Detalle_Item_Orden_Id", related_name="actividades")
    cantidad_unidades = models.PositiveIntegerField(db_column="Cantidad_unidades")
    # Hora en que el lote quedó disponible (entró a la cola de su estación).
    hora_inicio_espera = models.DateTimeField(null=True, blank=True, db_column="Hora_inicio_espera")
    hora_inicio = models.DateTimeField(null=True, blank=True, db_column="Hora_Inicio")
    hora_fin = models.DateTimeField(null=True, blank=True, db_column="Hora_Fin")

    class Meta:
        db_table = "Actividad_Tarea"
        indexes = [
            models.Index(fields=["estacion", "hora_inicio_espera"]),
            models.Index(fields=["estacion", "hora_inicio"]),
        ]

    @property
    def estado(self) -> str:
        """Estado deducido de las marcas de tiempo: sin hora de espera = BLOQUEADA (faltan predecesoras),
        con hora de espera = EN_COLA, con inicio = EN_CURSO, con término = TERMINADA.
        """
        if self.hora_fin:
            return EstadoTarea.TERMINADA
        if self.hora_inicio:
            return EstadoTarea.EN_CURSO
        if self.hora_inicio_espera:
            return EstadoTarea.EN_COLA
        return EstadoTarea.BLOQUEADA

    def tiempo_en_estacion(self) -> float | None:
        """Segundos desde el inicio hasta el término del lote (None si no ha terminado)."""
        if self.hora_inicio and self.hora_fin:
            return (self.hora_fin - self.hora_inicio).total_seconds()
        return None

    def espera(self) -> float | None:
        """Segundos que el lote esperó en la cola: desde que quedó disponible hasta que comenzó."""
        if self.hora_inicio_espera and self.hora_inicio:
            return (self.hora_inicio - self.hora_inicio_espera).total_seconds()
        return None

    def __str__(self):
        return f"{self.tarea_item.tarea} × {self.cantidad_unidades} (orden #{self.detalle_item_orden.orden_id})"
