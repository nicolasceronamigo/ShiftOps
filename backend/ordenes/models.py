"""Órdenes: Orden y Detalle_Item_Orden."""
from django.db import models


class OrigenOrden(models.TextChoices):
    """Procedencia de la orden: SIMULADA (PMV y demo), POS (cuenta técnica del POS) o TANDA (orden interna
    con que se registra la cocción de una tanda; nunca cuenta como orden de cliente).
    """
    SIMULADA = "SIMULADA", "Simulada"
    POS = "POS", "POS del local"
    TANDA = "TANDA", "Tanda planificada (producción para el holding)"


class Orden(models.Model):
    """Orden del local. Sus horas definen los tres tiempos (RF-07): llegada, inicio de la primera tarea
    (Hora_inicio_cola) y término de la última (Hora_entrega).
    """
    id = models.AutoField(primary_key=True, db_column="Id")
    hora_llegada = models.DateTimeField(db_column="Hora_llegada")
    origen = models.CharField(max_length=10, choices=OrigenOrden.choices, default=OrigenOrden.SIMULADA,
                              db_column="Origen")
    # Hora en que comienza la primera tarea de la orden (fin del tiempo en cola).
    hora_inicio_cola = models.DateTimeField(null=True, blank=True, db_column="Hora_inicio_cola")
    # Hora en que termina la última tarea de la orden (Despacho).
    hora_entrega = models.DateTimeField(null=True, blank=True, db_column="Hora_entrega")

    class Meta:
        db_table = "Orden"
        ordering = ["-hora_llegada"]
        indexes = [models.Index(fields=["hora_llegada"])]

    def __str__(self):
        return f"Orden #{self.id}"

    def esta_lista(self) -> bool:
        """Lista para entrega cuando terminó su último lote (RF-05)."""
        return self.hora_entrega is not None

    def tiempo_en_cola(self) -> float | None:
        """Segundos desde la llegada hasta que comenzó la primera tarea."""
        if self.hora_inicio_cola:
            return (self.hora_inicio_cola - self.hora_llegada).total_seconds()
        return None

    def tiempo_entrega(self) -> float | None:
        """Segundos desde la llegada hasta que terminó la última tarea."""
        if self.hora_entrega:
            return (self.hora_entrega - self.hora_llegada).total_seconds()
        return None


class DetalleItemOrden(models.Model):
    """Producto y cantidad de una orden; de cada detalle salen los lotes por paso de receta."""
    id = models.AutoField(primary_key=True, db_column="Id")
    item = models.ForeignKey("recetas.Item", on_delete=models.PROTECT, db_column="Item_Id", related_name="detalles")
    orden = models.ForeignKey(Orden, on_delete=models.PROTECT, db_column="Orden_Id", related_name="detalles")
    cantidad_items = models.PositiveIntegerField(db_column="Cantidad_Items")
    detalle = models.CharField(max_length=200, blank=True, default="", db_column="Detalle")
    total = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, db_column="Total",
                                help_text="Monto informado por el POS (opcional)")

    class Meta:
        db_table = "Detalle_Item_Orden"

    def __str__(self):
        return f"{self.item} × {self.cantidad_items} (orden #{self.orden_id})"
