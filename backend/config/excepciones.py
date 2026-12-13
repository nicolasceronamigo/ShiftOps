"""Manejo de errores de la API: un registro con datos asociados no se puede borrar (sin borrado en cascada)."""
from django.db.models import ProtectedError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler


def manejador(exc, contexto):
    """Manejador de excepciones de DRF: convierte ProtectedError (borrar un registro en uso) en 409 con un
    mensaje claro, en vez de un error 500.
    """
    if isinstance(exc, ProtectedError):
        return Response({"detail": "No se puede eliminar: tiene registros asociados. Márquelo como inactivo para "
                                   "conservar su historial."}, status=status.HTTP_409_CONFLICT)
    return exception_handler(exc, contexto)
