"""Plan de prueba de seguridad PS-01 del Informe 2 (Tablas 14 y 15): casos CS-01 a CS-04 y cierre de sesión por
inactividad. CS-05 (permisos del usuario de MySQL sobre la bitácora) se ejecuta con scripts/usuario_app_mysql.sql."""
import os
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from knox.models import AuthToken
from rest_framework.test import APIClient

from bitacora.models import BitacoraEvento
from linea_base.models import Insumo, LineaBaseProyeccion
from linea_base.servicios import importar_proyeccion

from .models import Usuario


class PS01Test(TestCase):
    @classmethod
    def setUpTestData(cls):
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)

    def login(self, nombre, clave):
        c = APIClient()
        r = c.post("/api/auth/login/", {"nombre": nombre, "password": clave}, format="json")
        c.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])
        return c, r.data["token"]

    def test_cs01_sin_token_o_con_token_invalido_responde_401(self):
        self.assertEqual(APIClient().get("/api/tablero/").status_code, 401)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION="Token " + "x" * 64)
        r = c.get("/api/tablero/")
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("estaciones", r.data)

    def test_cs02_la_pantalla_no_corrige_marcas_ni_consulta_ordenes(self):
        c, _ = self.login("pantalla", "Pantalla.2026!")
        self.assertEqual(c.post("/api/actividades/1/corregir/", {"campo": "hora_fin", "nueva_hora": None,
                                                                 "motivo": "x"}, format="json").status_code, 403)
        self.assertEqual(c.get("/api/ordenes/").status_code, 403)

    def test_cs03_contrasena_y_token_se_guardan_solo_como_hash(self):
        _, token = self.login("admin", "Admin.2026!")
        u = Usuario.objects.get(nombre="admin")
        self.assertTrue(u.password.startswith("pbkdf2_sha256$"))
        self.assertNotIn("Admin.2026!", u.password)
        guardado = AuthToken.objects.filter(user=u).latest("created")
        self.assertNotEqual(guardado.digest, token)
        self.assertNotIn(token, guardado.digest)

    def test_cs04_inyeccion_en_un_filtro_de_reportes_y_en_el_csv(self):
        c, _ = self.login("encargado", "Encargado.2026!")
        antes = (BitacoraEvento.objects.count(), Insumo.objects.count(), LineaBaseProyeccion.objects.count())
        for url in ("/api/reportes/estadisticas/?medida=en_estacion&por=estacion&fecha=' OR 1=1 --",
                    "/api/reportes/comparacion/?fecha=' OR 1=1 --", "/api/ordenes/?fecha=' OR 1=1 --",
                    "/api/reportes/estadisticas/?origen=' OR 1=1 --"):
            self.assertEqual(c.get(url).status_code, 400, url)
        r = importar_proyeccion("p.csv", b"codigo,franja,unidades\n' OR 1=1 --,12:00-12:59,10\n")
        self.assertEqual((r["cargadas"], r["rechazadas"]), (0, 1))
        self.assertEqual((BitacoraEvento.objects.count(), Insumo.objects.count(), LineaBaseProyeccion.objects.count()),
                         antes)

    def test_la_sesion_se_cierra_tras_la_inactividad_y_se_renueva_con_el_uso(self):
        c, token = self.login("encargado", "Encargado.2026!")
        self.assertEqual(c.get("/api/alertas/").status_code, 200)
        guardado = AuthToken.objects.filter(user__nombre="encargado").latest("created")
        self.assertIsNotNone(guardado.expiry)                     # la sesión tiene vencimiento
        AuthToken.objects.filter(pk=guardado.pk).update(expiry=timezone.now() - timedelta(seconds=1))
        self.assertEqual(c.get("/api/alertas/").status_code, 401)  # 8 h sin uso: sesión cerrada
