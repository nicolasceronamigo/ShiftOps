"""Control de acceso por rol (RF-13, OWASP A01)."""
from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import Rol


def roles(*permitidos):
    """Permite el acceso solo a usuarios autenticados con alguno de los roles indicados."""
    class _Roles(BasePermission):
        def has_permission(self, request, view):
            u = request.user
            return bool(u and u.is_authenticated and u.is_active and u.rol in permitidos)
    _Roles.__name__ = "Roles_" + "_".join(permitidos)
    return _Roles


class LecturaTodosEscrituraAdmin(BasePermission):
    """Catálogos: cualquier usuario autenticado lee; solo el Administrador modifica."""
    def has_permission(self, request, view):
        u = request.user
        if not (u and u.is_authenticated and u.is_active):
            return False
        return request.method in SAFE_METHODS or u.rol == Rol.ADMINISTRADOR


class LecturaTodosEscrituraSupervision(BasePermission):
    """Recetas (RF-02): cualquier usuario autenticado lee; el Encargado y el Administrador modifican."""
    def has_permission(self, request, view):
        u = request.user
        if not (u and u.is_authenticated and u.is_active):
            return False
        return request.method in SAFE_METHODS or u.rol in (Rol.ADMINISTRADOR, Rol.ENCARGADO)


SUPERVISION = (Rol.ADMINISTRADOR, Rol.ENCARGADO)
CAPTURA = (Rol.ADMINISTRADOR, Rol.ENCARGADO, Rol.PANTALLA)
ORDENES = (Rol.ADMINISTRADOR, Rol.POS)
