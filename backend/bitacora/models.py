"""Bitácora de eventos (solo inserción)."""
from django.db import models


class TipoEvento(models.TextChoices):
    """Tipos de evento de la bitácora: pulsaciones, correcciones y cambios de dotación."""
    INICIO = "INICIO", "Inicio de lote"
    TERMINO = "TERMINO", "Término de lote"
    SIN_TAREA = "SIN_TAREA", "Pulsación sin tarea"
    TECLA_DESCONOCIDA = "TECLA_DESCONOCIDA", "Tecla sin botón asignado"
    CORRECCION = "CORRECCION", "Corrección de marca"
    DOTACION = "DOTACION", "Cambio de dotación de la estación"


class BitacoraEvento(models.Model):
    """Registro de solo inserción de todo lo que ocurre en la operación (RF-06, RNF-05). Una corrección no
    modifica eventos: agrega uno nuevo con el motivo, la marca original y el usuario. En producción, además, el usuario de
    MySQL de la aplicación no tiene UPDATE ni DELETE sobre esta tabla (CS-05).
    """
    id = models.AutoField(primary_key=True, db_column="Id")
    tipo_evento = models.CharField(max_length=20, choices=TipoEvento.choices, db_column="tipo_evento")
    tecla = models.CharField(max_length=10, blank=True, default="", db_column="tecla")
    hora_servidor = models.DateTimeField(db_column="hora_servidor")
    motivo_correccion = models.CharField(max_length=255, blank=True, default="", db_column="motivo_correccion")
    estacion = models.ForeignKey("operacion.Estacion", on_delete=models.PROTECT, null=True, blank=True,
                                 db_column="estacion_id", related_name="eventos")
    # Usuario que hizo una corrección o un cambio de dotación (RF-06). Queda vacío en las pulsaciones del botón:
    # los eventos de estación no identifican a quien presiona (RNF-06).
    usuario = models.ForeignKey("cuentas.Usuario", on_delete=models.PROTECT, null=True, blank=True,
                                db_column="Usuario_Id", related_name="eventos")
    actividad_tarea = models.ForeignKey("operacion.ActividadTarea", on_delete=models.PROTECT, null=True, blank=True,
                                        db_column="actividad_tarea_id", related_name="eventos")

    class Meta:
        db_table = "Bitacora_Evento"
        ordering = ["-hora_servidor"]
        indexes = [models.Index(fields=["estacion", "hora_servidor"])]

    def save(self, *args, **kwargs):
        # Solo inserción: un evento existente no se modifica.
        """Solo permite crear eventos; modificar uno existente lanza un error."""
        if self.pk is not None and BitacoraEvento.objects.filter(pk=self.pk).exists():
            raise PermissionError("La bitácora es de solo inserción")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Los eventos no se eliminan."""
        raise PermissionError("La bitácora es de solo inserción")

    def __str__(self):
        return f"{self.hora_servidor:%H:%M:%S} {self.tipo_evento} {self.estacion or ''}"
