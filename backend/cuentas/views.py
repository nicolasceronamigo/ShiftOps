"""Inicio y cierre de sesión con tokens django-rest-knox (guardados como hash, vencen tras 8 h sin uso).
El inicio de sesión tiene límite de intentos por dirección (ScopedRateThrottle «login»)."""
from django.contrib.auth import authenticate
from knox.models import AuthToken
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .serializers import LoginSerializer


class LoginView(APIView):
    """POST {nombre, password} → token. Knox guarda solo el hash del token."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        datos = LoginSerializer(data=request.data)
        if not datos.is_valid():
            # Entrada vacía, de tipo incorrecto o demasiado larga: se rechaza sin consultar la base de datos.
            return Response({"detail": "Datos de inicio de sesión no válidos", "errores": datos.errors},
                            status=status.HTTP_400_BAD_REQUEST)
        usuario = authenticate(request, nombre=datos.validated_data["nombre"],
                               password=datos.validated_data["password"])
        if usuario is None or not usuario.is_active:
            return Response({"detail": "Usuario o contraseña incorrectos"}, status=status.HTTP_400_BAD_REQUEST)
        _, token = AuthToken.objects.create(usuario)
        return Response({"token": token, "nombre": usuario.nombre, "rol": usuario.rol})


class LogoutView(APIView):
    """Invalida el token de la sesión actual en el servidor."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        request._auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class YoView(APIView):
    """Datos del usuario autenticado (nombre y rol), usados por el frontend para el menú por rol."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"nombre": request.user.nombre, "rol": request.user.rol})
