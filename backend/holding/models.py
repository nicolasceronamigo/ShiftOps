"""Holding y merma: Item_Almacenado y Merma."""
from django.db import models
from django.utils import timezone


class ItemAlmacenado(models.Model):
    """Producto listo guardado en el holding (RF-04). Se llena al terminar una tanda y vence en
    `hora_merma` (hora de almacenamiento + caducidad del insumo).
    """
    id = models.AutoField(primary_key=True, db_column="Id")
    item = models.ForeignKey("recetas.Item", on_delete=models.PROTECT, db_column="Item_Id", related_name="almacenados")
    cantidad_disponible = models.PositiveIntegerField(db_column="Cantidad_disponible")
    hora_almacenado = models.DateTimeField(db_column="Hora_Almacenado")
    # Hora límite: si no se usa antes, se registra como merma.
    hora_merma = models.DateTimeField(db_column="Hora_Merma")

    class Meta:
        db_table = "Item_Almacenado"
        ordering = ["hora_almacenado"]

    def __str__(self):
        return f"{self.item} × {self.cantidad_disponible} (vence {self.hora_merma:%H:%M})"

    def esta_vencido(self, hora=None) -> bool:
        """True si ya pasó su hora límite; lo vencido no se entrega y pasa a merma."""
        return (hora or timezone.now()) >= self.hora_merma


class Merma(models.Model):
    """Porciones vencidas en el holding, con la hora en que se registraron para asignarlas a una franja (RF-18)."""
    id = models.AutoField(primary_key=True, db_column="Id")
    item = models.ForeignKey("recetas.Item", on_delete=models.PROTECT, db_column="Item_Id", related_name="mermas")
    cantidad = models.PositiveIntegerField(db_column="Cantidad")
    precio_total = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                       db_column="Precio_Total")
    hora_registro = models.DateTimeField(default=timezone.now, db_column="Hora_registro")

    class Meta:
        db_table = "Merma"

    def __str__(self):
        return f"Merma {self.item} × {self.cantidad}"
