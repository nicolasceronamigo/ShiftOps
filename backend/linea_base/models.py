"""Línea base (Vista 1): Insumo y Linea_Base_Proyeccion."""
from django.db import models


class Insumo(models.Model):
    """Insumo que se prepara por tandas (por ejemplo, papas prefritas). Define porciones por bolsa, bolsas por
    parada de la freidora, caducidad en el holding y el paso de receta que lo produce (Tarea_Item_Id).
    """
    id = models.AutoField(primary_key=True, db_column="Id")
    codigo = models.CharField(max_length=20, unique=True, db_column="codigo")
    nombre = models.CharField(max_length=80, db_column="nombre")
    unidades_por_bolsa = models.PositiveIntegerField(db_column="unidades_por_bolsa")
    caducidad_minutos = models.PositiveIntegerField(db_column="caducidad_minutos")
    bolsas_por_parada = models.PositiveIntegerField(db_column="bolsas_por_parada")
    unidad_inventario = models.CharField(max_length=20, default="bolsa", db_column="unidad_inventario")
    # Paso de la receta que se cocina por tandas con este insumo (por ejemplo, «Freír papas» de «Papas fritas»).
    # Del paso salen el producto que queda en el holding y la estación cuya cola muestra las tandas (RF-17).
    tarea_item = models.ForeignKey("recetas.TareaItem", on_delete=models.PROTECT, null=True, blank=True,
                                   db_column="Tarea_Item_Id", related_name="insumos")

    class Meta:
        db_table = "Insumo"
        ordering = ["codigo"]

    def __str__(self):
        return f"{self.codigo} · {self.nombre}"


class LineaBaseProyeccion(models.Model):
    """Unidades proyectadas por insumo y franja de una hora, e inventario entregado (RF-16, RF-18)."""
    id = models.AutoField(primary_key=True, db_column="Id")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, db_column="insumo_id", related_name="proyecciones")
    franja_horaria = models.CharField(max_length=20, db_column="franja_horaria", help_text="Ej.: 12:00-12:59")
    inventario_entregado = models.PositiveIntegerField(default=0, db_column="inventario_entregado",
                                                       help_text="Bolsas entregadas al turno")
    insumo_proyectado = models.PositiveIntegerField(db_column="insumo_proyectado", help_text="Unidades proyectadas")

    class Meta:
        db_table = "Linea_Base_Proyeccion"
        unique_together = [("insumo", "franja_horaria")]

    def __str__(self):
        return f"{self.insumo} · {self.franja_horaria}: {self.insumo_proyectado} u."

    def calcular_bolsas_y_tandas(self, incremento: float) -> dict:
        """Bolsas = ⌈unidades × (1 + incremento) ÷ unidades por bolsa⌉; tandas = ⌈bolsas ÷ bolsas por parada⌉."""
        from analisis import calculos
        return calculos.bolsas_y_tandas(self.insumo_proyectado, incremento, self.insumo.unidades_por_bolsa,
                                        self.insumo.bolsas_por_parada)

    @staticmethod
    def importar_proyeccion(nombre_archivo: str, contenido: bytes) -> dict:
        """Importa la proyección desde CSV o Excel (RF-16); ver linea_base.servicios.importar_proyeccion."""
        from .servicios import importar_proyeccion
        return importar_proyeccion(nombre_archivo, contenido)
