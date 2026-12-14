"""Tabla Usuario del modelo de datos.

Nicolás definió Usuario(Id, nombre, rol). Django necesita además guardar la
contraseña (como hash PBKDF2, nunca en texto plano) y si la cuenta está activa,
por eso el modelo extiende AbstractBaseUser, que agrega las columnas
password y last_login.
"""
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.contrib.auth.password_validation import validate_password
from django.db import models


class Rol(models.TextChoices):
    """Roles del sistema (RF-13). POS no es una persona: es la cuenta técnica con que el POS del local envía órdenes."""
    ADMINISTRADOR = "ADMINISTRADOR", "Administrador"
    ENCARGADO = "ENCARGADO", "Encargado"
    PANTALLA = "PANTALLA", "Pantalla de estación"
    POS = "POS", "Cuenta de servicio del POS"


class UsuarioManager(BaseUserManager):
    """Crea usuarios por `nombre` (no por correo) con la contraseña guardada como hash PBKDF2."""
    def create_user(self, nombre, password=None, rol=Rol.PANTALLA, validar_clave=True, **extra):
        """Crea el usuario y guarda su contraseña como hash.

        Por defecto se exigen los validadores de contraseña de Django (AUTH_PASSWORD_VALIDATORS: largo mínimo,
        no demasiado común, no solo numérica y no parecida al nombre); si no se cumplen se lanza ValidationError.
        `validar_clave=False` existe solo para las cuentas de demostración de `cargar_demo`, que son de desarrollo local.
        """
        if not nombre:
            raise ValueError("El usuario debe tener nombre")
        usuario = self.model(nombre=nombre, rol=rol, **extra)
        if validar_clave:
            validate_password(password, user=usuario)
        usuario.set_password(password)  # guarda el hash, no la contraseña
        usuario.save(using=self._db)
        return usuario

    def create_superuser(self, nombre, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self.create_user(nombre, password, rol=Rol.ADMINISTRADOR, **extra)


class Usuario(AbstractBaseUser, PermissionsMixin):
    """Cuenta de acceso (tabla Usuario). Solo identifica a quien opera el sistema, nunca a los operarios de
    estación: la pantalla de estación usa una cuenta compartida de rol PANTALLA (RNF-06).
    """
    id = models.AutoField(primary_key=True, db_column="Id")
    nombre = models.CharField(max_length=60, unique=True, db_column="nombre")
    rol = models.CharField(max_length=20, choices=Rol.choices, default=Rol.PANTALLA, db_column="rol")
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    USERNAME_FIELD = "nombre"
    REQUIRED_FIELDS = []

    objects = UsuarioManager()

    class Meta:
        db_table = "Usuario"

    def __str__(self):
        return f"{self.nombre} ({self.rol})"
