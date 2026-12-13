"""Análisis del proceso: Resumen_Estadistico."""
from django.db import models


class ResumenEstadistico(models.Model):
    """Resumen guardado por estación y franja de una hora: tiempo promedio y utilización."""
    id = models.AutoField(primary_key=True, db_column="Id")
    estacion = models.ForeignKey("operacion.Estacion", on_delete=models.PROTECT, db_column="estacion_id",
                                 related_name="resumenes")
    franja_horaria = models.CharField(max_length=20, db_column="franja_horaria")
    promedio_tiempo = models.FloatField(db_column="promedio_tiempo", help_text="Segundos")
    percentil_90 = models.FloatField(db_column="percentil_90", help_text="Segundos")
    porcentaje_utilizacion = models.FloatField(db_column="porcentaje_utilizacion")

    class Meta:
        db_table = "Resumen_Estadistico"

    def __str__(self):
        return f"{self.estacion} · {self.franja_horaria}"
