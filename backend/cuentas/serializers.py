"""Validación de los datos de entrada del inicio de sesión (OWASP A07, A05).

Se limita el largo de los campos para rechazar entradas desproporcionadas antes de consultar la base de datos.
El largo máximo del nombre coincide con la columna `nombre` de la tabla Usuario (60 caracteres).
"""
from rest_framework import serializers

NOMBRE_MAX = 60
CLAVE_MAX = 128


class LoginSerializer(serializers.Serializer):
    """POST /api/auth/login/ → {nombre, password}. Ambos campos son texto obligatorio con largo máximo."""
    nombre = serializers.CharField(max_length=NOMBRE_MAX, trim_whitespace=True)
    # La contraseña no se recorta: los espacios pueden formar parte de ella.
    password = serializers.CharField(max_length=CLAVE_MAX, trim_whitespace=False, write_only=True)
