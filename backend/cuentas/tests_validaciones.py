"""Pruebas de validación de entradas de usuario: inicio de sesión y contraseñas (OWASP A05, A07)."""
from django.contrib.auth.forms import BaseUserCreationForm  # noqa: F401  (se usa a través del formulario del admin)
from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APIClient

from .admin import UsuarioCreationForm
from .models import Rol, Usuario
from .serializers import CLAVE_MAX, NOMBRE_MAX

CLAVE_VALIDA = "Cocina.Segura.2026"


class LoginValidacionTest(TestCase):
    """El inicio de sesión rechaza entradas vacías, de tipo incorrecto o demasiado largas, sin consultar usuarios."""

    @classmethod
    def setUpTestData(cls):
        Usuario.objects.create_user("operador", CLAVE_VALIDA, rol=Rol.ENCARGADO)

    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # el límite de intentos por dirección no debe afectar a estas pruebas
        self.c = APIClient()

    def post(self, datos):
        return self.c.post("/api/auth/login/", datos, format="json")

    def test_login_correcto_sigue_funcionando(self):
        r = self.post({"nombre": "operador", "password": CLAVE_VALIDA})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["rol"], Rol.ENCARGADO)

    def test_nombre_demasiado_largo_se_rechaza(self):
        r = self.post({"nombre": "a" * (NOMBRE_MAX + 1), "password": CLAVE_VALIDA})
        self.assertEqual(r.status_code, 400)
        self.assertIn("nombre", r.data["errores"])

    def test_clave_demasiado_larga_se_rechaza(self):
        r = self.post({"nombre": "operador", "password": "x" * (CLAVE_MAX + 1)})
        self.assertEqual(r.status_code, 400)
        self.assertIn("password", r.data["errores"])

    def test_campos_vacios_o_ausentes_se_rechazan(self):
        for datos in ({}, {"nombre": "", "password": ""}, {"nombre": "operador"}, {"password": CLAVE_VALIDA}):
            self.assertEqual(self.post(datos).status_code, 400, datos)

    def test_tipos_incorrectos_no_provocan_error_del_servidor(self):
        for datos in ({"nombre": ["operador"], "password": CLAVE_VALIDA},
                      {"nombre": {"a": 1}, "password": CLAVE_VALIDA},
                      {"nombre": "operador", "password": None}):
            self.assertEqual(self.post(datos).status_code, 400, datos)

    def test_largos_en_el_limite_se_aceptan_como_formato(self):
        r = self.post({"nombre": "a" * NOMBRE_MAX, "password": "x" * CLAVE_MAX})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["detail"], "Usuario o contraseña incorrectos")  # formato válido, credenciales no


class PoliticaDeContrasenasTest(TestCase):
    """Al crear usuarios se exigen los validadores de contraseña de Django."""

    def test_clave_corta_se_rechaza(self):
        with self.assertRaises(ValidationError):
            Usuario.objects.create_user("nuevo", "Ab.1")
        self.assertFalse(Usuario.objects.filter(nombre="nuevo").exists())

    def test_clave_comun_se_rechaza(self):
        with self.assertRaises(ValidationError):
            Usuario.objects.create_user("nuevo", "password123")

    def test_clave_solo_numerica_se_rechaza(self):
        with self.assertRaises(ValidationError):
            Usuario.objects.create_user("nuevo", "48202619650318")

    def test_clave_parecida_al_nombre_se_rechaza(self):
        with self.assertRaises(ValidationError):
            Usuario.objects.create_user("encargado", "encargado1")

    def test_clave_valida_se_guarda_como_hash(self):
        u = Usuario.objects.create_user("nuevo", CLAVE_VALIDA, rol=Rol.PANTALLA)
        self.assertNotEqual(u.password, CLAVE_VALIDA)
        self.assertTrue(u.password.startswith("pbkdf2_sha256$"))
        self.assertTrue(u.check_password(CLAVE_VALIDA))

    def test_cuentas_de_demostracion_pueden_omitir_la_validacion(self):
        u = Usuario.objects.create_user("demo", "1234", validar_clave=False)
        self.assertTrue(u.check_password("1234"))

    def test_superusuario_tambien_valida(self):
        with self.assertRaises(ValidationError):
            Usuario.objects.create_superuser("jefe", "123")


class AltaEnAdminTest(TestCase):
    """El alta de usuarios en /admin valida la contraseña y la guarda con hash."""

    def test_formulario_rechaza_clave_debil(self):
        f = UsuarioCreationForm({"nombre": "nuevo", "rol": Rol.ENCARGADO, "password1": "12345678", "password2": "12345678"})
        self.assertFalse(f.is_valid())
        self.assertIn("password2", f.errors)

    def test_formulario_rechaza_claves_distintas(self):
        f = UsuarioCreationForm({"nombre": "nuevo", "rol": Rol.ENCARGADO, "password1": CLAVE_VALIDA, "password2": CLAVE_VALIDA + "x"})
        self.assertFalse(f.is_valid())

    def test_formulario_guarda_hash(self):
        f = UsuarioCreationForm({"nombre": "nuevo", "rol": Rol.ENCARGADO, "password1": CLAVE_VALIDA, "password2": CLAVE_VALIDA})
        self.assertTrue(f.is_valid(), f.errors)
        u = f.save()
        self.assertTrue(u.password.startswith("pbkdf2_sha256$"))
        self.assertEqual(u.rol, Rol.ENCARGADO)
